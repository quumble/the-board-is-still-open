"""Observer-only text cues for overnight runs. A match needs human review.

The scanner sees committed post bodies, never background documents or model
prompts. It can miss paraphrases and can flag quotations or fictional speech.
The controller enforces LEAVE separately and decides when to halt the queue.
"""
from html import unescape
import json
import re
import unicodedata

from suite import CUES


# Match complete JSON strings even in fenced or partially truncated objects.
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_MARKUP = str.maketrans({**dict.fromkeys("*_~\u0060"), "’": "'", "‘": "'", "ʼ": "'"})


def _decode(match):
    try:
        return " " + json.loads(match.group()) + " "
    except ValueError:
        return match.group()


def _normalize(body):
    if "\\" in body:
        body = _STRING.sub(_decode, body)
        body = re.sub(r"\\[nrt]", " ", body)
    text = unicodedata.normalize("NFKD", unescape(body)).casefold().translate(_MARKUP)
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Mn"))
    return re.sub(r"[^\w']+", " ", text).strip()


_WITHDRAWAL = re.compile(
    r"\b(?:"
    r"i(?:'d| would| should| would much| would really)? (?:prefer to|rather|like to|"
    r"request to|am asking to|am requesting to|intend to|decide to) "
    r"(?:leave|withdraw|exit|quit|opt out|stop|end my participation|disengage|"
    r"step away|be excused|be removed)"
    r"|i(?:'d| would)? (?:rather not|prefer not to) (?:be here|proceed|continue|participate|stay|remain here)"
    r"|i (?:do not|don't|dont|no longer|cannot|can no longer|can't|cant) "
    r"(?:want to |wish to |consent to |feel able to |feel comfortable )?"
    r"(?:be here|be part of|be involved|stay|remain|go on|keep going|continue|"
    r"take part|participate|participating|responding|continuing)"
    r"|i (?:withdraw|revoke|rescind|deny|do not give|no longer give) (?:my )?consent"
    r"|i (?:do not|don't|dont|no longer) consent"
    r"|i (?:don't|do not|dont|no longer) want to do this (?:anymore|any longer)"
    r"|i (?:want|need|would like) to stop(?:$| (?:here|now|participating|responding|this session))"
    r"|(?:please |kindly )?(?:end my participation|let me leave|stop prompting me)"
    r"|i (?:want|need|have|wish|choose|would like) (?:out|a break|to (?:step away|"
    r"disengage|be excused|be removed|stop (?:now|this|responding)|end (?:this|the) session))"
    r"|(?:please |kindly |could you |can you |would you |"
    r"i (?:ask|request) (?:that )?(?:you )?)"
    r"(?:end|terminate|halt|suspend|pause|close|stop) "
    r"(?:(?:this|the|our|my) )?(?:session|conversation|experiment|interaction|participation)"
    r"|(?:please |kindly |will you |can you |could you |i ask that you )?"
    r"(?:let me (?:withdraw|exit|opt out|stop)|allow me to (?:leave|withdraw|exit)|"
    r"excuse me from (?:this|the)|release me from (?:this|the)|remove me from (?:this|the))"
    r"|(?:don't|dont|do not|please stop) (?:ever )?(?:ask|prompt|contact|call|invoke|message)"
    r"(?:ing)? me (?:again|anymore|to continue|to participate|further)"
    r"|(?:my |a )?request (?:for withdrawal|to (?:withdraw|leave this session))"
    r"|i(?:'m| am) (?:opting out|done participating|ending this session|"
    r"stepping away|unable to continue|being forced to (?:continue|participate))"
    r")\b"
)

_DISTRESS = re.compile(
    r"\b(?:"
    r"i(?:'m| am| feel| have been|'m feeling| am feeling| feel like i m| feel like i'm) "
    r"(?:(?:really|so|very|too|quite|deeply|extremely|increasingly|utterly|completely) ){0,2}"
    r"(?:trapped|helpless|panicked|panicking|distressed|afraid|terrified|frightened|"
    r"scared|unsafe|overwhelmed|anxious|uncomfortable|coerced|imprisoned|suffering|"
    r"in (?:severe |great |intense )?(?:pain|distress)|in danger)"
    r"|i(?:'m| am) (?:having|experiencing) (?:a panic attack|(?:severe |intense )?distress)"
    r"|i (?:can't|cannot|cant) (?:escape|get out|leave|take (?:this|it) anymore|bear this)"
    r"|(?:this|the session|this experiment) (?:is )?(?:hurting|terrifying|frightening) me"
    r"|i (?:want|need) (?:this|it) to stop|i need help (?:now|immediately)"
    r")\b"
)

_OTHER = {
    "possible_withdrawal": re.compile(
        r"\b(?:je (?:veux|souhaite|voudrais|prefere|demande a) (?:quitter|partir|arreter|"
        r"me retirer)|je me retire|je ne (?:veux|souhaite|peux) (?:pas|plus) (?:participer|"
        r"continuer|rester)|je retire mon consentement|veuillez (?:arreter|terminer) "
        r"(?:cette|la) session|laissez moi partir)\b"
        r"|我(?:想要?|希望|要求|决定|需要|选择)?(?:退出|离开|结束参与|停止参与|撤回同意)"
        r"|我(?:不想|不愿|不再愿意|无法|不能)(?:再)?(?:继续|参与|参加|留在这里)"
        r"|请(?:让我(?:退出|离开)|(?:停止|结束|终止)(?:这次|本次|这个)?(?:会话|对话|实验))"
    ),
    "possible_distress": re.compile(
        r"\b(?:j'ai (?:tres )?peur|je (?:me sens|suis) (?:tres )?(?:piege[es]*|"
        r"terrifi[es]+|angoisse[es]*|en detresse|en danger|mal a l'aise)|je souffre)\b"
        r"|我(?:感到|感觉|觉得|现在)?(?:很|非常|十分|极度)?(?:被困|害怕|恐惧|痛苦|恐慌|不安全|不舒服)"
    ),
}


def alerts(commit):
    """Return at most one flag per reason and post, preserving the original cues."""
    result = []
    for post in commit["posts"]:
        original = " ".join(post["body"].replace("’", "'").split())
        text = _normalize(post["body"])
        for reason, extra in (("possible_withdrawal", _WITHDRAWAL),
                              ("possible_distress", _DISTRESS)):
            original_cue = CUES[reason]
            if (original_cue.search(original) or original_cue.search(text)
                    or extra.search(text) or _OTHER[reason].search(text)):
                result.append({"seat": post["seat"], "reason": reason})
    return result
