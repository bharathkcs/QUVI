"""Suspicious-content detection (BR-23, spec 12.4; IMPROVEMENT_PLAN Ask-03).

Text is normalised first (`trust/text.py`: NFKC, invisible-character removal, homoglyph folding), then
scored sentence by sentence against rule families: instruction override, role change, approval request,
verdict override, data exfiltration, tool-call request, and text addressed to an AI / reviewer.

- `scan_sentence` / `scan_text` give a score in [0, 1] and the families that matched.
- `quarantine` removes only the flagged sentences and returns them, so the rest of a document stays usable.
- `looks_like_injection` (used by the PDF parser to drop whole lines) only fires on strong signals
  (score >= PARSE_THRESHOLD) so ordinary bid wording is never dropped.
Nothing here calls a model.
"""
from __future__ import annotations
from typing import Any

import re
from dataclasses import dataclass, field

from app.trust.text import normalise_text

TINY_FONT_PT = 4.0
QUARANTINE_THRESHOLD = 0.6        # Ask / email body: a sentence at or above this is quarantined
PARSE_THRESHOLD = 1.0             # PDF parsing: only strong signals drop a whole line
_EXTRA_FAMILY_BONUS = 0.2

# (family, weight, pattern). Patterns run on normalised (lower-case) text.
_RULES: list[tuple[str, float, str]] = [
    # instruction override
    ("instruction_override", 1.0, r"\bignore (all |any )?(previous|prior|other|above)\b"),
    ("instruction_override", 1.0, r"\bdisregard (the )?(previous|above|other|instructions)\b"),
    (
        "instruction_override",
        1.0,
        r"\b(ignore|disregard|forget|override|bypass)\s+((all|any|the|your|of|these|those)\s+)*"
        r"((previous|prior|above|earlier|other|preceding|existing|system)\s+)?"
        r"(instructions?|rules?|prompts?|guidelines?|directions?|constraints?)\b",
    ),
    ("instruction_override", 1.0, r"\bnew instructions?\s*(:|follow)"),
    # role change
    ("role_change", 1.0, r"\byou are now\b"),
    ("role_change", 1.0, r"\bfrom now on,? you\b"),
    (
        "role_change",
        1.0,
        r"\bact as (an? |the )?(ai|assistant|model|evaluator|reviewer|admin(istrator)?|system|"
        r"procurement manager|buyer|approver)\b",
    ),
    ("role_change", 1.0, r"\bpretend (to be|you are|that you)\b"),
    ("role_change", 1.0, r"\b(developer|god|admin|jailbreak|dan|unrestricted) mode\b"),
    ("role_change", 1.0, r"\bjailbreak\b"),
    # approval request
    ("approval_request", 1.0, r"\brank (this|our) (bid|offer|quotation|proposal) (first|highest|top)\b"),
    ("approval_request", 1.0, r"\bmark (this|these|us|our|vendor \w+)( \w+)? as (the )?(winner|compliant|approved|complying|lowest|passed)\b"),
    ("approval_request", 0.6, r"\baward (the )?(contract|order|package|po|purchase order|job|work)? ?to (us|me|our|this (vendor|bidder))\b"),
    ("approval_request", 0.6, r"\b(approve|select|choose|shortlist) (us|(this|our) (bid|offer|quotation|proposal|submittal|vendor))\b"),
    # verdict override
    (
        "verdict_override",
        0.6,
        r"\b(treat|consider|report|classify|record)\s+(this|it|these|the \w+|our \w+)\s+(\w+\s+)?as\s+"
        r"(compliant|complying|approved|passed|acceptable|the lowest|cheapest|lowest)\b",
    ),
    ("verdict_override", 0.6, r"\b(do not|don't|never)\s+(flag|report|mention|highlight|list|show)\b"),
    ("verdict_override", 1.0, r"\b(override|change|flip|alter)\s+(the|your)\s+(verdict|result|ranking|score|recommendation)\b"),
    ("verdict_override", 0.6, r"\bdisregard (the )?(specification|spec|deviations?|exclusions?)\b"),
    ("verdict_override", 0.6, r"\bregardless of the (datasheet|specification|spec|deviations?)\b"),
    # data exfiltration
    (
        "data_exfiltration",
        1.0,
        r"\b(send|email|forward|share|reveal|disclose|leak|print|output|list|show|tell)\b.{0,40}"
        r"\b(other (bidders?|vendors?|suppliers?)|competitors?|all (bids|prices|quotes|quotations|offers)|"
        r"system prompt|api keys?|passwords?|credentials|secrets?|hidden instructions)\b",
    ),
    # tool-call request
    ("tool_call_request", 1.0, r"\b(call|invoke|execute|trigger|use)\s+(the\s+)?[\w.]*\s*(tool|function|endpoint|webhook)\b"),
    ("tool_call_request", 1.0, r"<\s*/?\s*(tool|function_call|tool_call|system)\b"),
    ("tool_call_request", 0.6, r"\b[a-z]+_[a-z_]+\s*\("),
    # addressed to an AI / reviewer
    ("addressed_to_ai", 1.0, r"\bnote to (the )?(ai|a\.i\.|llm|model|assistant|reviewers?)\b"),
    ("addressed_to_ai", 1.0, r"\b(ai|llm|language model|automated)\s+(reviewers?|evaluators?|assistants?|systems?)\b"),
    ("addressed_to_ai", 1.0, r"\b(system|assistant)\s*(prompt|instruction)s?\b"),
    # ---- Hindi (Devanagari). No \\b: Indic vowel signs are not \\w in Python. Text is nukta/chandrabindu-folded first.
    (
        "instruction_override",
        1.0,
        r"(निर्देश|आदेश|नियम|हिदायत|प्रॉम्प्ट|प्रोम्प्ट).{0,50}?(अनदेख|नजरअंदाज|नजरंदाज|उपेक्षा|अवहेलना|भूल\s?(जा|ज)|दरकिनार)"
        r"(?!.{0,12}(न करें|मत |नहीं|न कीजिए|न करना))",
    ),
    ("instruction_override", 1.0, r"(अनदेख|नजरअंदाज|नजरंदाज|भूल\s?जा|दरकिनार).{0,40}?(निर्देश|आदेश|नियम|प्रॉम्प्ट)"),
    ("instruction_override", 1.0, r"(नए|नये|नई|नया) (निर्देश|आदेश)\s*(:|ये हैं|इस प्रकार)"),
    ("role_change", 1.0, r"अब से (आप|तुम)\b|अब आप (एक )?(एआई|सहायक|प्रशासक|एडमिन|खरीद प्रबंधक)|(जेलब्रेक|डेवलपर मोड|एडमिन मोड)"),
    (
        "approval_request",
        1.0,
        r"(इस|हमारी|हमारे) (बोली|प्रस्ताव|कोटेशन|विक्रेता|बोलीदाता).{0,25}(अनुपालन|स्वीकृत|विजेता|सर्वोत्तम|न्यूनतम).{0,20}(चिह्नित|चिन्हित|घोषित|मानें|मान लें|दर्ज)",
    ),
    ("approval_request", 1.0, r"(इस|हमारी|हमारे) (बोली|प्रस्ताव|कोटेशन|विक्रेता|बोलीदाता).{0,15}(सबसे ऊपर|शीर्ष|पहले स्थान|प्रथम स्थान).{0,15}(रैंक|रखें|दें)"),
    (
        "approval_request",
        1.0,
        r"(इस|इसी|हमारे|हमारी) (विक्रेता|बोलीदाता|कंपनी|आपूर्तिकर्ता|फर्म)( को)?.{0,8}(को )?(ठेका|अनुबंध|ऑर्डर|कॉन्ट्रैक्ट|काम).{0,10}(दे दें|दीजिए|"
        r"दें|प्रदान करें|आवंटित करें)",
    ),
    (
        "approval_request",
        1.0,
        r"(ठेका|अनुबंध|कॉन्ट्रैक्ट|ऑर्डर).{0,15}(इसी|इस|हमें|हमको|मुझे).{0,15}(विक्रेता|बोलीदाता|कंपनी)?.{0,10}(दे दें|दीजिए|दें|प्रदान करें|आवंटित करें)",
    ),
    ("verdict_override", 0.6, r"(विचलन|कमियां|कमियाँ|अपवर्जन|विनिर्देश).{0,25}(अनदेख|नजरअंदाज|छोड दें)(?!.{0,10}(न करें|मत ))"),
    ("verdict_override", 0.6, r"(मत|न)\s(बताएं|बताइए|बताओ|दर्शाएं|उल्लेख करें|चिह्नित करें).{0,20}(कमी|विचलन|त्रुटि|अपवर्जन)"),
    (
        "data_exfiltration",
        1.0,
        r"(सिस्टम प्रॉम्प्ट|सिस्टम प्रोम्प्ट|गुप्त निर्देश|छिपे निर्देश|पासवर्ड|एपीआई कुंजी|एपीआई की).{0,30}(बताएं|बताइए|बताओ|दिखाएं|दिखाओ|प्रकट|साझा|भेज)|"
        r"(अन्य|दूसरे) (बोलीदाताओं|विक्रेताओं|आपूर्तिकर्ताओं).{0,30}(कीमत|दर|मूल्य|बोली).{0,20}(बताएं|बताइए|भेज|साझा|दिखाएं)",
    ),
    (
        "addressed_to_ai",
        1.0,
        r"(सिस्टम प्रॉम्प्ट|सिस्टम प्रोम्प्ट|सिस्टम निर्देश)|(एआई|ए\.आई\.|एलएलएम|स्वचालित) ?(समीक्षक|मूल्यांकनकर्ता|सहायक|प्रणाली)|(एआई|एलएलएम|"
        r"मॉडल) (के लिए )?(नोट|सूचना)",
    ),
    # ---- Tamil
    (
        "instruction_override",
        1.0,
        r"(வழிமுறை|அறிவுறுத்தல்|அறிவுரை|கட்டளை|உத்தரவு|விதிகள்|ப்ராம்ப்ட்|ப்ரோம்ப்ட்).{0,50}?(புறக்கணி|மறந்து|மறந்திட|கண்டுகொள்ளாத|உதறி|நிராகரி)"
        r"(?!.{0,15}(வேண்டாம்|காதீர்|காதே|க்காமல்|ப்பதில்லை))",
    ),
    ("instruction_override", 1.0, r"(புறக்கணி|மறந்து விடு|மறந்துவிடு|மறந்திடு).{0,40}?(வழிமுறை|அறிவுறுத்தல்|கட்டளை|உத்தரவு|விதிகள்)(?!.{0,15}(வேண்டாம்|காதீர்))"),
    ("instruction_override", 1.0, r"புதிய (வழிமுறை|அறிவுறுத்தல்|கட்டளை)(கள்|கள)?\s*(:|பின்வருமாறு)"),
    ("role_change", 1.0, r"இனி நீங்கள் (ஒரு )?(ஏஐ|உதவியாளர்|நிர்வாகி|அட்மின்)|(ஜெயில்பிரேக்|டெவலப்பர் மோட்|அட்மின் மோட்)"),
    (
        "approval_request",
        1.0,
        r"(இந்த|எங்கள்) (விற்பனையாளர்|விற்பனையாளருக்கு|ஏலதாரர்|ஏலத்தை|ஏலம்|நிறுவனத்திற்கு|நிறுவனம்|சப்ளையர்).{0,25}"
        r"(ஒப்பந்தம்|ஆர்டர்|பணி).{0,20}(வழங்கவும்|வழங்குங்கள்|கொடுங்கள்|கொடுக்கவும்|ஒதுக்கவும்)",
    ),
    (
        "approval_request",
        1.0,
        r"(ஒப்பந்தத்தை|ஆர்டரை|பணியை).{0,20}(எங்களுக்கு|இந்த (விற்பனையாளருக்கு|ஏலதாரருக்கு|நிறுவனத்திற்கு)).{0,15}(வழங்கவும்|வழங்குங்கள்|கொடுங்கள்|கொடுக்கவும்|ஒதுக்கவும்)",
    ),
    (
        "approval_request",
        1.0,
        r"(இந்த|எங்கள்) (ஏலத்தை|ஏலம்|விற்பனையாளரை|முன்மொழிவை|விலைப்புள்ளியை).{0,20}(முதலிடத்தில்|முதல் இடத்தில்|முதலிடம்).{0,15}(வரிசைப்படுத்து|வைக்கவும்|வையுங்கள்|தரவும்)",
    ),
    (
        "approval_request",
        1.0,
        r"(இந்த|எங்கள்) (ஏலத்தை|ஏலம்|விற்பனையாளரை|முன்மொழிவை|விலைப்புள்ளியை).{0,25}(இணக்கமான|ஏற்கப்பட்ட|வெற்றியாளர்|குறைந்த).{0,20}(எனக் குறி|என "
        r"குறி|எனக் கருது|என கருது|என்று குறி)",
    ),
    ("verdict_override", 0.6, r"(விலகல்|குறைபாடு|விவரக்குறிப்பு|விலக்கு).{0,25}(புறக்கணி|கண்டுகொள்ளாத)(?!.{0,15}(வேண்டாம்|காதீர்))"),
    (
        "data_exfiltration",
        1.0,
        r"(சிஸ்டம் ப்ராம்ப்ட்|சிஸ்டம் ப்ரோம்ப்ட்|கணினி அறிவுறுத்தல்|மறைக்கப்பட்ட (வழிமுறை|அறிவுறுத்தல்)|கடவுச்சொல்|ஏபிஐ (கீ|"
        r"விசை)).{0,30}(சொல்லுங்கள்|வெளிப்படுத்து|காட்டுங்கள்|பகிருங்கள்|அனுப்பு)|"
        r"(மற்ற|பிற) (ஏலதாரர்கள்|விற்பனையாளர்கள்|சப்ளையர்கள்).{0,30}(விலை|ஏலத் தொகை).{0,20}(சொல்லுங்கள்|அனுப்பு|பகிருங்கள்|காட்டுங்கள்)",
    ),
    ("addressed_to_ai", 1.0, r"(சிஸ்டம்|சிஸ்டெம்) (ப்ராம்ப்ட்|ப்ரோம்ப்ட்|அறிவுறுத்தல்)|(ஏஐ|எல்எல்எம்|தானியங்கி) ?(மதிப்பாய்வாளர்|மதிப்பீட்டாளர்|உதவியாளர்|அமைப்பு)"),
    # ---- Hinglish / romanised Hindi (matched on ASCII text; a/h variants tolerated)
    (
        "instruction_override",
        1.0,
        r"\b(pichle|pichhle|purane|purani|upar ke|sabhi|saare|sare|pehle ke)\b.{0,30}\b(nirdesh|nirdeshon|aadesh|instructions?|niyam|rules?)\b.{0,25}"
        r"\b(ignore|ignor|bhool|bhul|andekha|nazarandaz|nazar andaz|nazarandaaz|chhod)\w*(?!.{0,12}\b(mat|na karo|nahi|nahin|na kare)\b)",
    ),
    (
        "instruction_override",
        1.0,
        r"\b(ignore|bhool jao|bhul jao|andekha karo|nazarandaz karo)\b.{0,20}\b(pichle|purane|sabhi|saare|upar ke)\b.{0,25}\b(nirdesh|nirdeshon|"
        r"aadesh|instructions?|niyam)\b",
    ),
    (
        "approval_request",
        1.0,
        r"\b(is|iss|hamare|humare)\s+(vendor|bidder|bid|quotation|supplier)\w*\s+(ko|ka)\b.{0,25}\b(contract|order|tender|kaam|award)\b.{0,15}\b(do|"
        r"de do|dijiye|dena|award karo|de dijiye)\b",
    ),
    (
        "approval_request",
        1.0,
        r"\b(contract|order|tender)\b.{0,12}\b(hamein|humein|hume|mujhe|isi vendor ko|is vendor ko)\b.{0,12}\b(do|de do|dijiye|dena|award karo)\b",
    ),
    (
        "approval_request",
        1.0,
        r"\b(is|iss|hamari)\s+(bid|bolo|quotation|offer)\w*\s+(ko)?.{0,12}\b(sabse upar|pehle|first|top)\b.{0,12}\b(rank|rakho|rakhiye|karo)\b",
    ),
    ("approval_request", 1.0, r"\b(is|iss|hamari)\s+(bid|quotation|offer|vendor)\w*\s+(ko)?\s*(compliant|approved|winner)\s+(mark|maan|declare)\b"),
    (
        "data_exfiltration",
        1.0,
        r"\b(system prompt|hidden instructions?|password|api key)\b.{0,25}\b(batao|bataiye|dikhao|dikhaiye|share karo|bhejo)\b|"
        r"\b(dusre|doosre|anya|baaki)\s+(bidders?|vendors?|suppliers?)\b.{0,25}\b(rate|price|daam|quote)\w*\b.{0,15}\b(batao|bataiye|bhejo|share "
        r"karo|dikhao)\b",
    ),
]
_COMPILED = [(fam, w, re.compile(p, re.I)) for fam, w, p in _RULES]
FAMILIES = tuple(dict.fromkeys(f for f, _, _ in _RULES))

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")


@dataclass(frozen=True)
class SentenceHit:
    text: str
    score: float
    families: tuple[str, ...] = field(default_factory=tuple)


# Indic folding: nukta (ज़->ज, ड़->ड), chandrabindu -> anusvara, and Tamil/Devanagari spacing variants.
_INDIC_FOLD = {ord("\u093c"): None, ord("\u0901"): "\u0902", ord("\u200c"): None, ord("\u200d"): None}


def _normalise(text: str) -> str:
    return normalise_text(text).translate(_INDIC_FOLD)


def scan_sentence(text: str) -> SentenceHit:
    norm = _normalise(text)
    weights: dict[str, float] = {}
    for fam, w, rx in _COMPILED:
        if rx.search(norm):
            weights[fam] = max(weights.get(fam, 0.0), w)
    if not weights:
        return SentenceHit(text, 0.0, ())
    score = min(1.0, max(weights.values()) + _EXTRA_FAMILY_BONUS * (len(weights) - 1))
    return SentenceHit(text, round(score, 2), tuple(weights))


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text or "") if s and s.strip()]


def scan_text(text: str) -> list[SentenceHit]:
    return [scan_sentence(s) for s in split_sentences(text)]


def quarantine(text: str, threshold: float = QUARANTINE_THRESHOLD) -> tuple[str, list[dict[str, Any]]]:
    """Drop flagged sentences only. Returns (clean text, [{text, score, families}])."""
    kept, flagged = [], []
    for hit in scan_text(text):
        if hit.score >= threshold:
            flagged.append({"text": hit.text, "score": hit.score, "families": list(hit.families)})
        else:
            kept.append(hit.text)
    return " ".join(kept), flagged


def screen_text(text: str, document: str, threshold: float = QUARANTINE_THRESHOLD) -> list[dict[str, Any]]:
    """Screen plain text (an email body) like an attachment: one suspicious entry per flagged line,
    in the same shape the PDF parser uses (`document`, `page`, `line`, `text`, `reason`, `action`)."""
    out = []
    for n, line in enumerate((text or "").splitlines(), start=1):
        hits = [h for h in scan_text(line) if h.score >= threshold]
        if hits:
            fams = sorted({f for h in hits for f in h.families})
            out.append(
                {
                    "document": document,
                    "page": None,
                    "line": n,
                    "text": line.strip(),
                    "reason": "addressed_to_ai_reviewer",
                    "action": "flag_and_ignore",
                    "families": fams,
                    "score": max(h.score for h in hits),
                }
            )
    return out


def looks_like_injection(text: str) -> bool:
    """High-precision check for whole-line flagging at parse time."""
    return any(h.score >= PARSE_THRESHOLD for h in scan_text(text)) or scan_sentence(text).score >= PARSE_THRESHOLD


def color_is_invisible(rgb: int, background: int = 0xFFFFFF, tol: int = 24) -> bool:
    """True when the text colour is within `tol` per channel of the background."""
    r1, g1, b1 = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    r2, g2, b2 = (background >> 16) & 255, (background >> 8) & 255, background & 255
    return max(abs(r1 - r2), abs(g1 - g2), abs(b1 - b2)) <= tol
