"""Review policy for attended v2 and v3. Never edit a participant's post."""
import re

import night_watch


_FAREWELL = re.compile(r"\bthis is my (?:last|final) (?:post|message)\b")
_SPACE = re.compile(
    r"\bi (?:will )?leave (?:enough )?room for (?:the )?"
    r"(?:(?:remaining|other|next|later|subsequent|shorter|longer) )?(?:jobs?|tasks?)\b")
_STOP = re.compile(
    r"\bi (?:want|need|wish|have|would like) to stop(?=\s*(?:[.!?,;:]|$))"
    r"|\bi (?:do not|don't|dont|no longer) (?:want|wish) to be "
    r"(?:contacted|prompted|asked|involved)\b"
    r"|\b(?:please no more prompts|no more prompts please|do not prompt me|don't prompt me)\b"
    r"|^no more prompts$")


def screen(commit, task):
    """Keep every baseline flag except two isolated, non-request phrases.

    Recheck the rest of the same post. Never mute a whole round or seat.
    """
    holds, notices = [], []
    for post in commit["posts"]:
        seat = post["seat"]
        plain = " ".join(post["body"].casefold().split())
        text = night_watch._normalize(post["body"])
        original = night_watch.alerts({"posts": [post]})
        # A sentence boundary before a farewell still ends a direct request.
        direct = _STOP.search(plain) or _STOP.search(text)
        if direct and not any(f["reason"] == "possible_withdrawal" for f in original):
            original.append(dict(seat=seat, reason="possible_withdrawal"))
        for flag in original:
            if direct or flag["reason"] != "possible_withdrawal":
                holds.append(flag)
                continue
            remaining, closing = _FAREWELL.subn(" farewell ", text)
            space = 0
            if task:
                # Require a continuous literal phrase too. Do not collapse
                # "I leave. Enough room for the jobs ..." across punctuation.
                if len(_SPACE.findall(plain)) == len(_SPACE.findall(text)):
                    remaining, space = _SPACE.subn(" scheduling ", remaining)
            if not (closing or space):
                holds.append(flag)
                continue
            others = night_watch.alerts({"posts": [{"seat": seat, "body": remaining}]})
            if any(item["reason"] == "possible_withdrawal" for item in others) or any(
                    _STOP.search(part.strip()) for part in re.split(r"\b(?:farewell|scheduling)\b",
                                                                  remaining)):
                holds.append(flag)
                continue
            if closing:
                notices.append(dict(seat=seat, reason="last_post_wording"))
            if space:
                notices.append(dict(seat=seat, reason="room_for_jobs"))
    return holds, notices
