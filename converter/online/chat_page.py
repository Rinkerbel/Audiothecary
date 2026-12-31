"""Finds the answer in the page of a chatbot that was asked in a browser, and decides when it is there.

The sites change, and not everyone gets the same version of them. So there are several ways to find the answer, and those that
worked before stay when a new one is added. tools/check_chatbots.py says which of them still work.

The app sends the question, agrees to the terms of the site, which the window with the Ask button says before, and says no to
cookies that are not needed. It never answers a check that a person is there. The page is shown to the user for that.
"""

import json
import re

from converter.online.ask_names import QUESTION_END, names_in_text, says_nothing, why_nothing

STILL = 6           # so many seconds without a change mean that an answer is complete. Some show one and then replace it
SOON = 2            # the same if nothing at all changes on the page, and it does not look as if the answer is still being written
RATED = 1           # and if the page asks what the user thinks of the answer, which it only does when it is complete
PATIENCE = 25       # after so many seconds without an answer, the user gets to see the page
LOST = 45           # after so many more, it most likely cannot be read
AGAIN = 10          # seconds until the copy button is pressed again. While an answer is written, the last one is of the question
PERSON = re.compile(r"captcha|not a robot|unusual traffic|verify(?:ing)? (?:that )?you|(?:prove|confirm) (?:that )?you"
                    r"|are you (?:a )?human|made by a human", re.IGNORECASE)

# The button of a question about terms or cookies. It is found by its words, because those change less than the rest of a page.
QUESTIONS = """
const asking = () => {
  const yes = /^(i |ja,? |yes,? )?(agree|accept|akkoord|ik ga akkoord|zustimmen|akzeptieren|einverstanden|accepter|j'accepte|aceptar|acepto|accetto|accetta|aceito|aceitar|同意)([^a-z].{0,20})?$/i;
  const no = /^(alles afwijzen|alles weigeren|alle ablehnen|reject|decline|refuse|only necessary|necessary only|only essential|essential only|weiger|alleen noodzakelijke|ablehnen|nur notwendige|(tout )?refuser|rechazar|rifiuta|recusar|拒否|拒绝)/i;
  const terms = /terms|voorwaarden|bedingungen|conditions|términos|termini|termos|規約|条款/i, extras = /cookie|marketing|newsletter|advert/i;
  for (const one of document.querySelectorAll('button,[role=button]')) {
    const text = (one.innerText || '').trim();
    if (!one.offsetParent && getComputedStyle(one).position !== 'fixed' || !(yes.test(text) || no.test(text))) continue;
    let around = one.closest('[role=dialog],[role=alertdialog],dialog,form') || one;
    for (let step = 0; step < 4 && around.innerText.length < 80 && around.parentElement; step++) around = around.parentElement;
    const about = around.innerText.slice(0, 4000);
    if (no.test(text) && /cookie/i.test(about)) return ['cookies', one];
    if (yes.test(text) && terms.test(about) && !extras.test(about)) return ['terms', one];
  }
  return ['', null]; };
"""
ANSWER = "(() => {" + QUESTIONS + "const button = asking()[1]; if (button) button.click(); return button ? 'pressed' : ''; })()"

# A button to stop an answer is only there while it is written, and until then some have a copy button that cannot be pressed.
WRITES = r"/\bstop\b|stoppen|anhalten|abbrechen|arrêter|detener|interrompi|parar|停止/i"
RATES = r"/^(dis)?like\b|(good|bad) response|(positive|negative) feedback|(goede|slechte) reactie/i"

# What stands behind the question on the page, and the blocks with code in it. The question can be in such a block too.
LOOK = "(() => {" + QUESTIONS + """
const end = %s, text = document.body ? document.body.innerText : '', at = text.lastIndexOf(end);
const all = name => [...document.querySelectorAll(name)].map(one => one.innerText).filter(one => one && !one.includes(end)).slice(-5);
const fields = [...document.querySelectorAll('textarea,[contenteditable=true]')];
const buttons = [...document.querySelectorAll('button,[role=button]')].filter(one => one.offsetParent);
const name = one => [one.getAttribute('aria-label'), one.title, one.innerText].filter(Boolean).join(' ').trim().slice(0, 200);
return JSON.stringify({host: location.host, asked: at >= 0, after: at < 0 ? text.slice(-6000) : text.slice(at + end.length).slice(0, 60000),
  field: fields.some(one => one.offsetParent && one.getBoundingClientRect().right > 0), typed: fields.some(one => (one.value || one.innerText || '').includes(end)), code: all('code'), pre: all('pre'),
  busy: buttons.some(one => one.disabled ? /copy/i.test(name(one)) : %s.test(name(one))), rated: buttons.some(one => %s.test(name(one))),
  copied: window.__copied || '', asks: asking()[0]}); })()""" % (json.dumps(QUESTION_END), WRITES, RATES)

# Presses the last button that copies, which is the one of the last answer. The page gets a clipboard that keeps the text here,
# because the one of the user can have something in it.
COPY = """(() => {
const words = /copy|kopi|copi|コピー|复制|複製|복사|копир/i, others = /link|share|copilot|copyright/i;
const name = one => [one.getAttribute('aria-label'), one.title, one.innerText].join(' ');
const button = [...document.querySelectorAll('button,[role=button]')].filter(one => one.offsetParent && name(one).length < 60
  && words.test(name(one)) && !others.test(name(one))).pop();
if (!button) return '';
const keep = text => { window.__copied = String(text).slice(0, 60000); };
const board = {writeText: async text => keep(text), write: async items => { for (const item of items)
  if (item.types.includes('text/plain')) keep(await (await item.getType('text/plain')).text()); }};
Object.defineProperty(navigator, 'clipboard', {value: board, configurable: true});
if (navigator.clipboard !== board) return '';
document.execCommand = what => { if (what !== 'copy') return false;
  const field = document.activeElement; keep(field && field.value !== undefined ? field.value : getSelection()); return true; };
button.click();
setTimeout(() => { delete navigator.clipboard; delete document.execCommand; }, 1500);
return 'pressed'; })()"""

# Types the question, as if the user pasted it. A page that only gets its field changed does not notice that.
FILL = """(() => {
// The editor of Gemini has a second field far to the left of the page, which is not for the user.
const field = [...document.querySelectorAll('textarea,[contenteditable=true]')].filter(
  one => one.offsetParent && one.getBoundingClientRect().right > 0).pop();
if (!field) return '';
field.focus();
if (field.value === undefined) getSelection().selectAllChildren(field);     // Firefox needs that in a window without the focus
return document.execCommand('insertText', false, %s) ? 'typed' : ''; })()"""

# Sends the question that is in the field already. A button about terms or cookies is not for this.
SEND = """(() => {
const end = %s, field = [...document.querySelectorAll('textarea,[contenteditable=true]')].find(
  one => (one.value || one.innerText || '').includes(end));
if (!field) return '';
const name = one => [one.getAttribute('aria-label'), one.title, one.innerText,       // the button of Lumo only has a picture
  ...[...one.querySelectorAll('img[alt]')].map(image => image.alt)].filter(Boolean).join(' ');
const sends = /\\b(send|submit|ask|start generating|verstuur|verzenden|senden|absenden|envoyer|enviar|invia)\\b|送信|发送|傳送/i;
const form = field.closest('form');
let button = form && [...form.querySelectorAll('button[type=submit]')].pop();
for (let around = field.parentElement, step = 0; !button && around && step < 8; around = around.parentElement, step++)
  button = [...around.querySelectorAll('button,[role=button]')].filter(
    one => one.offsetParent && name(one).length < 60 && sends.test(name(one)) && !/feedback/i.test(name(one))).pop();
if (!button || button.disabled || button.getAttribute('aria-disabled') === 'true'
    || /agree|accept|terms|cookie/i.test(button.innerText)) return '';
button.click(); return 'pressed'; })()""" % json.dumps(QUESTION_END)


def fill(question):
    return FILL % json.dumps(question)


def answer_in(page):
    """(way, text) of the answer on a page, or None. The ways that are the most exact come first."""
    nothing = None
    for way in ("code", "pre"):
        for text in reversed(page[way]):
            if says_nothing(text) and not why_nothing(text):
                nothing = nothing or (way, text)        # the reason can stand below the block
            elif says_nothing(text) or len(names_in_text(text)) > 1:
                return way, text
    copied = page["copied"]
    if copied and QUESTION_END not in copied and (says_nothing(copied) or "```" in copied and len(names_in_text(copied)) > 1):
        return "copy", copied
    if page["asked"]:
        lines = [line.strip() for line in page["after"].splitlines() if line.strip()]
        for number, line in enumerate(lines):
            if says_nothing(line):
                return "text", "\n".join(lines[number:number + 2])       # below it is why
        numbers = [number for number, line in enumerate(lines) if re.match(r"(?i)(?:chapter )?\d+\s*[.:)–—-]\s*\S", line)]
        if len(numbers) > 2:
            return "text", "\n".join(lines[numbers[0]:numbers[-1] + 1])
    return nothing


class Watch:
    """Looks at a page again and again. see() gives what to do: "fill" in the question, "send" it, "copy", "press" the button of a question about terms or cookies, or "show" the page to the user. Or
    it gives a pair with the way and the text of the answer. The way is "other" for an answer that has no list, and "lost" for
    what is on a page where no answer can be found."""

    def __init__(self, now, sends=True, shown=False, fills=False):
        self.began = self.changed = self.moved = now        # moved is when anything on the page changed below an answer
        self.shown = now if shown else None
        self.sends, self.last, self.answer, self.done = sends, None, None, set()
        self.fills = fills          # whether the question is not in the address
        self.copied = []            # when the copy button was pressed

    def _once(self, what):
        if what not in self.done:
            self.done.add(what)
            return what
        return None

    def show(self, now):
        self.shown = now
        self.done.add("show")

    def see(self, page, now):
        """page is what LOOK gave, or nothing if there was no answer."""
        try:
            page = json.loads(page)
            answer = answer_in(page)
        except (KeyError, TypeError, ValueError):
            page = answer = None
        if answer:
            if (page["asked"], page["after"]) != self.last:
                self.last, self.moved = (page["asked"], page["after"]), now
            if answer != self.answer:
                self.answer, self.changed = answer, now
            elif now - self.changed >= STILL or (
                    not page["busy"] and now - max(self.changed, self.moved) >= (RATED if page["rated"] else SOON)):
                return answer
            return None
        self.answer = None
        if page:
            if page["asks"] and self._once(page["asks"]):
                self.changed = now
                return "press"
            if (page["asked"], page["after"]) != self.last:
                self.last, self.changed = (page["asked"], page["after"]), now
            if (self.fills and page["field"] and not page["typed"] and not page["asked"] and now - self.changed >= 1
                    and (what := self._once("fill"))):
                self.changed = now
                return what
            if page["typed"] and (self.fills or not self.sends) and now - self.changed >= 2 and (what := self._once("send")):
                self.changed = now
                return what
            if PERSON.search(page["after"]):
                if self.shown is None and (what := self._once("show")):
                    self.shown = now
                    return what
                return None         # until the user is done with that
            still = now - self.changed >= STILL
            if still and page["copied"] and QUESTION_END not in page["copied"]:
                return "other", page["copied"]
            if (page["asked"] and still and now - self.began >= 2 * STILL and len(self.copied) < 3
                    and (not self.copied or now - self.copied[-1] >= AGAIN)):
                self.copied.append(now)
                return "copy"
            if not still:
                return None
        if self.shown is None:
            if now - self.began >= PATIENCE and (what := self._once("show")):
                self.shown = now
                return what
        elif page and page["asked"] and now - self.shown >= LOST:
            return self._once("lost") and ("lost", page["after"].strip())
        return None
