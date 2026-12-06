# i18n review list (Hindi and Tamil)

English is the source language. Hindi (`hi`) and Tamil (`ta`) strings for the sign-in, access and Settings screens were
written without a native-speaker review. Settings shows a quiet note ("Hindi and Tamil text is awaiting review by a
native speaker."). Files: `web/public/i18n/{en,hi,ta}.json` (flat map, English text is the key). Admin overrides
(console, Content) win over these files at runtime, so a reviewer can correct a string without a release.

How to review: for each key below, read the `hi` and `ta` value in the JSON files and fix wording, formality and length
(buttons must stay short). When done, delete the key from this list.

Keys needing native review (new in W1/W6):

| Key (English) |
|---|
| Password or PIN |
| Continue |
| Show password |
| Hide password |
| New here? Just pick a password or 4-digit PIN. Already registered? Enter yours. |
| Signing in… |
| Use at least 4 characters. |
| Enter your email and a password or PIN to continue. |
| Try the sample project |
| Sign out |
| Sign-in and access |
| Password, PIN and who can open this project |
| Change your password or PIN |
| Other devices are signed out when you change it. |
| Current password or PIN |
| New password or PIN |
| Change |
| Password or PIN changed. |
| People with access |
| The owner can invite people by email. They must have signed in once first. |
| Their email |
| Role |
| Owner |
| Approver |
| Viewer |
| Can confirm awards |
| Can look and ask, but cannot change anything |
| Invite |
| Invited. |
| Remove |
| Removed. |
| Only the project owner can invite people. |
| Load a project first to manage who has access. |
| Hindi and Tamil text is awaiting review by a native speaker. |
| Choose a language |
| The replay used by "Try the sample project". No AI key is needed. |

Notes:
- The sample-project button reuses the key "Try the sample project". The older key "Load recorded run" is no longer shown.
- The `hi` and `ta` text of `The replay used by "Try the sample project"...` still quotes the old button wording from
  the earlier translation; it needs a native fix.
- The older 467 keys were translated before this work; they are also unreviewed by a native speaker.
- The vendor bid portal and the operator console are English only by design (vendors and operators); not in scope.
