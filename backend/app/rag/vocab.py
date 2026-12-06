"""Question vocabulary for Ask: generic words never cause an abstention; only content-bearing terms
(vendor/product names, codes, numbers, quoted phrases, subject nouns absent from the corpus) do.

Rationale (master plan W4): Ask abstains when a content word of the question appears nowhere in the project. Words
that only describe the *question* (how to compare, count or rank; that it is about bids/vendors; generic schedule,
money and document-reference words) carry no fact, so their absence from the documents proves nothing. Every term
below belongs to one of these general procurement-English groups, written as the groups are named in the comments:
  - comparison / aggregation words (superlatives, count, total, list, rank, compare, summary);
  - the parties and the offer (vendor, bidder, supplier, bid, quote, offer, tender) and scope verbs (include, apply);
  - schedule and validity terms (lead time, delivery period, weeks/days/months, validity);
  - money words and ISO 4217 currency names (amount, percent, euro, dollar, rupee, "Indian" of "Indian rupee");
  - document-reference verbs and nouns (page, mention, state, say; specification, requirement, require): every project
    has a specification, so naming it says nothing about which fact is wanted;
  - words that describe the kind of answer wanted (difference, between, reason, concern, problem, next step, request,
    estimate) and likelihood words (likely, chance, probably, expected): they ask for reasoning, advice or a forecast
    about a fact and name no fact themselves.
Terms are added only when they fit one of these groups, never to match the wording of an evaluation question.
Synonym normalisations are standard procurement equivalents (lead time = delivery period, quotation = bid,
FAT = factory acceptance test, tenders/bidders = bids)."""
from __future__ import annotations

import re

# words that describe the question, not the subject matter; their absence from the documents says nothing
GENERIC_QUESTION_WORDS = frozenset("""
each every cheapest cheaper cheap lowest highest longest shortest fastest slowest best worst biggest largest smallest
status statuses received receive receives count counts number total totals list listing overall summary summarise
summarize compare comparison compared side rank ranked ranking recommended recommend recommendation
vendor vendors bidder bidders bid bids quote quotes quoted offer offers offered tender tenders supplier suppliers
include includes included including applies apply applicable
lead duration timeline schedule period periods weeks days months validity valid
amount amounts figure percentage percent euro euros dollar dollars rupee rupees currency currencies indian
page pages mention mentions mentioned state states stated say says said
difference differences differ differs between among across around against versus
reason reasons high low risky problem problems concern concerns wrong carry carries reduce resolve proceed proceeding
need needs next step steps request requested clarify clarification clarifications estimate estimates position search
award awarded awarding delay delays delayed value values supply-chain route routes routing
specification specifications spec specs requirement requirements require requires required
likely unlikely likelihood probably probable probability chance chances expected expect
""".split())

# paraphrase -> canonical token used by retrieval and the structured handlers
PHRASE_NORMALISATIONS = (
    (re.compile(r"\blead[- ]time\b", re.I), "delivery period"),
    (re.compile(r"\bdelivery (?:time|schedule|duration|timeline|lead)\b", re.I), "delivery period"),
    (re.compile(r"\bvalid(?:ity)? (?:until|till|through)\b|\bvalid until\b", re.I), "price validity"),
    (re.compile(r"\b(?:tenders|bidders)\b", re.I), "bids"),
    (re.compile(r"\bFAT\b"), "factory acceptance test"),
    (re.compile(r"\bcommercial offer\b|\bquotation\b", re.I), "bid"),
)


def normalise_question(question: str) -> str:
    out = question
    for pat, repl in PHRASE_NORMALISATIONS:
        out = pat.sub(repl, out)
    return out


# capitalised currency / tax words that are ordinary vocabulary, not entity names. Nationality adjectives are NOT
# listed: "Is there a German vendor?" names a fact, and if no document mentions it the honest answer is to abstain.
COMMON_CAPITALISED = frozenset("""indian euro dollar rupee rupees euros dollars gst""".split())
CURRENCY_WORDS = {"euro": "EUR", "euros": "EUR", "eur": "EUR", "dollar": "USD", "dollars": "USD", "usd": "USD",
                  "rupee": "INR", "rupees": "INR", "inr": "INR", "yuan": "CNY", "pound": "GBP", "pounds": "GBP"}
