"""Challenge 3: ``run_test`` with ``listen=True`` (since 0.10.0).

In Challenge 3 the receiver no longer learns when a message begins or how
long it is. The file of Challenge 2 keeps everything it had and grows by two
functions, ``send_message(text)`` and ``receive_message()``; the last line
becomes

    run_test(send_message, receive_message, calibrate, symbols=COLORS,
             codebook=CODEBOOK, gain=GAIN, integration_time=INTEGRATION_TIME,
             listen=True)

A run has four parts: a calibration as in Challenge 2 and three messages.
Each message is one to five real words in capital letters, drawn fresh by
the course server for every run, so its length is unknown in advance.

For each message, run_test calls ``receive_message()`` on the receiving
device first, at the common start of the part. The sender begins later,
after a pause that only the sending side knows: 3 to 15 seconds before the
first message, 2 to 6 before the others. On the stage, Nicolas can also
start the sender by hand. ``receive_message`` has to notice the beginning
by itself, read the message, notice the end, and return the text. Then
run_test calls it again for the next message, without a restart.

If ``receive_message`` has not returned 15 seconds after ``send_message``
has, the receiver has most likely not recognised the end (or never saw the
beginning). The run then stops: that message and all after it count as not
received.

The speed is measured as in Challenge 2, from the moment the sender begins
until ``send_message`` returns, so whatever you send to mark the beginning
and the end takes time too. Characters per second is the number of
characters of the three messages divided by that time. Next to it stands
the measured symbol rate, every colour the LED showed during
``send_message`` divided by the same time, and from it bits per second.

``text="HELLO"`` (or a list of texts) sends your own messages instead, as a
practice run with both devices on one laptop. ``simulate=True`` runs the
whole thing without any device: a simulated LED shines into a simulated
sensor inside this program. Both are practice runs that never count.

``partner="team-07"`` (since 0.11.0) is the interop test: two teams, two
laptops, one device on each. The sending laptop runs its team's own file,
the receiving laptop a receiver its team built from the other team's
specification, with the COLORS of that specification in the same order.
Both name the other team, and the course server pairs them. Everything
else runs as above.
"""

from __future__ import annotations

import math
import random
import secrets
import threading
import time
import urllib.error

from . import _challenge as c
from . import _https
from . import _word as w

_LEAD = 1.5          # seconds between "ready" and the start in a practice run
_GRACE = 15.0        # seconds the receiver may take after the sender is done
_POLL = 0.25         # seconds between two questions to the server while waiting
FIRST_PAUSE = (3.0, 15.0)   # seconds before the first message (as on the server)
NEXT_PAUSE = (2.0, 6.0)     # seconds before every further message
MAX_WORDS = 5

# All words of the course server, for practice runs
_ALL_WORDS = tuple(word for group in w._WORDS for word in group)


def _message(rng):
    return " ".join(rng.choice(_ALL_WORDS)
                    for _ in range(rng.randint(1, MAX_WORDS)))


def _pause(rng, index):
    low, high = FIRST_PAUSE if index == 0 else NEXT_PAUSE
    return round(rng.uniform(low, high), 2)


class _Stopped(Exception):
    """The run has ended early; the reason was already shown."""


def run_listen_test(send_message, receive_message, calibrate, symbols, codebook,
                    messages=3, team=None, gain=None, integration_time=None,
                    text=None, simulate=False, partner=None):
    """Challenge 3, called by run_test when it gets ``listen=True``."""
    if codebook is None:
        raise TypeError("Challenge 3 needs your CODEBOOK too: "
                        "run_test(..., codebook=CODEBOOK, listen=True)")
    labels = c._labels(symbols)
    w._check_codebook(codebook, labels)
    rgb = w._rgb_values(symbols, labels)
    texts = w._own_texts(text, codebook)
    if texts:
        messages = len(texts)
    if not isinstance(messages, int) or not 1 <= messages <= 10:
        raise ValueError("messages has to be a whole number from 1 to 10.")
    if partner is not None:
        if not isinstance(partner, str) or not partner.strip():
            raise TypeError('partner= is the name of the other team, as on the '
                            'challenge board, for example partner="team-07".')
        if texts or simulate:
            raise TypeError("The interop test runs with messages from the course "
                            "server and real devices: leave text= and simulate= "
                            "out when you use partner=.")

    if simulate:
        from . import _simulate
        c._roles = _simulate.devices()
        print(c._paint("Simulated devices: no hardware, a practice run that does "
                       "not count. It shows whether your logic works, not how "
                       "your real devices behave.", "yellow"))
    roles = c._choose_roles()
    role = ("both" if roles["sender"] and roles["receiver"]
            else "sender" if roles["sender"] else "receiver")
    if (texts or simulate) and role != "both":
        raise RuntimeError(
            "A run with your own text needs both devices on this laptop: it is a "
            "practice run without the course server. With two laptops, leave "
            "text= out.")
    if partner is not None and role == "both":
        raise RuntimeError(
            "The interop test needs two laptops, one device on each: your team's "
            "device on this laptop, the other team's device on theirs. Unplug "
            "the second device here.")
    some_device = roles["sender"] or roles["receiver"]

    settings = {}
    if roles["receiver"] is not None:
        sensor = roles["receiver"].sensor
        if gain is not None:
            sensor.set_gain(gain)
        if integration_time is not None:
            sensor.set_integration_time(integration_time)
        settings = {"gain": sensor.gain, "integration_time": sensor.integration_time}

    run = _start(role, labels, messages, team, some_device, settings,
                 c._alphabet(symbols, labels), w._codebook_id(codebook), texts,
                 practice=simulate, partner=partner)
    run.rgb = rgb
    if settings:
        print(f"Sensor of the receiver: gain {settings['gain']}x, "
              f"integration time {settings['integration_time']} ms.")
    try:
        _run(run, send_message, receive_message, calibrate)
    except _Stopped:
        pass
    finally:
        if roles["sender"] is not None:
            roles["sender"].led.off()
    return {**_report(run), **settings}


# --- Starting ---------------------------------------------------------------------

def _start(role, labels, messages, team, device, settings, alphabet, codebook_id,
           texts=None, practice=False, partner=None):
    """Asks the server for a new run of Challenge 3, or falls back to a
    practice run with both devices on this laptop."""
    problem = None
    rng = random.SystemRandom()

    def local(note):
        print(c._paint(note, "yellow"))
        run = c._Run(role, labels, messages, practice=True, run_id="practice")
        run.sequence = texts or [_message(rng) for _ in range(messages)]
        run.pauses = [_pause(rng, i) for i in range(len(run.sequence))]
        run.total = len(run.sequence) + 1
        return run

    if texts:
        return local("Practice run with your own text: it does not count.")
    if practice:
        return local("Practice run: it does not count.")
    if c._server() is not None:
        try:
            payload = {
                "challenge": 3, "role": role, "led_uid": device.led.uid,
                "sensor_uid": device.sensor.uid, "master_uid": device.master_uid,
                "team": team, "symbols": len(labels), "runs": messages,
                "codebook_id": codebook_id, "alphabet": alphabet,
                "join_id": secrets.token_urlsafe(12), **(settings or {})}
            if partner is not None:
                payload["partner"] = partner.strip()
            state = c._api("POST", "/api/runs/join", payload)
            run = c._Run(role, labels, messages, practice=False,
                         run_id=state["run_id"])
            run.total = state["total"]
            run.interop = state.get("interop")
            note = (c._paint("counts", "green") if state["counted"] else
                    c._paint("does NOT count (devices not registered)", "yellow"))
            if run.interop:
                print(f"Interop run: {c._paint(run.interop['sender'], 'bold')} sends "
                      f"by its own protocol, {c._paint(run.interop['receiver'], 'bold')} "
                      f"receives. {messages} messages with {len(labels)} colours, "
                      f"this run {note}.")
            else:
                print(f"Run for {c._paint(state['team'], 'bold')}: {messages} "
                      f"messages with {len(labels)} colours, this run {note}.")
            return run
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            problem = error
    if role != "both":
        raise RuntimeError(_https.unreachable(
            problem,
            "The course server cannot be reached. With two laptops, the server "
            "gives both the start, so this does not work offline. Check the "
            "WLAN, or plug both devices into one laptop for a practice run."))
    return local(_https.unreachable(
        problem, "The course server cannot be reached: PRACTICE RUN, it does "
        "not count."))


def _next_part(run, position, offset):
    """Says ready for this part and waits for its start. Returns the phase,
    the start in the clock of this laptop and what the part needs."""
    if run.practice:
        receiver = c._roles["receiver"]
        start = time.time() + _LEAD
        if position == 0:
            return {"phase": "calibrate", "start": start,
                    "slot": w._slot(receiver.sensor.integration_time)}
        index = position - 1
        return {"phase": "message", "start": start, "message": index,
                "text": run.sequence[index],
                "send_at": start + run.pauses[index]}
    state = c._api("POST", f"/api/runs/{run.id}/ready",
                   {"role": run.role, "position": position})
    if state["state"] == "running" and state.get("start") is None:
        state = c._wait(run, lambda s: s["state"] != "running"
                        or s["position"] != position or s.get("start") is not None,
                        "the other laptop")
    if state["state"] == "done":
        run.state = state
        raise _Stopped()
    if state["state"] != "running" or state["position"] != position:
        raise RuntimeError("The run went out of step with the server. Start "
                           "run_test again.")
    part = {**state, "start": state["start"] - offset}
    if part.get("send_at") is not None:
        part["send_at"] -= offset
    return part


# --- The run ----------------------------------------------------------------------

class _Result:
    """What a thread hands back: a value, or the error it stopped with."""

    def __init__(self):
        self.done = threading.Event()
        self.value = None
        self.error = None
        self.finished_at = None


def _in_thread(function):
    result = _Result()

    def work():
        try:
            result.value = function()
        except BaseException as error:          # shown and raised by the caller
            result.error = error
        finally:
            result.finished_at = time.time()
            result.done.set()

    threading.Thread(target=work, daemon=True).start()
    return result


def _state(run):
    return c._api("GET", f"/api/runs/{run.id}?role={run.role}")


def _wait_to_send(run, part, offset):
    """Waits for the moment the sender begins. With the server, it asks
    again and again, because Nicolas may start the sender earlier on the
    stage; the answers also tell the server this laptop is still there."""
    send_at = part["send_at"]
    while True:
        left = send_at - time.time()
        if left <= 0:
            return
        if run.practice:
            time.sleep(left)
            return
        time.sleep(min(_POLL, left))
        try:
            state = _state(run)
        except c.ServerError as error:
            print(c._paint(f"\n  {error}", "red"))
            raise _Stopped() from None
        if state.get("send_at") is not None:
            send_at = state["send_at"] - offset


def _run(run, send_message, receive_message, calibrate):
    sends = run.role in ("sender", "both")
    receives = run.role in ("receiver", "both")
    if not run.practice and run.role != "both":
        other = "receiving" if run.role == "sender" else "sending"
        c._wait(run, lambda s: s["state"] != "waiting", f"the {other} laptop")
    offset = 0.0 if run.practice else w._clock_offset()
    run.received, run.durations, run.colours = [], [], []
    led = c._roles["sender"].led if sends else None

    for position in range(run.total):
        part = _next_part(run, position, offset)
        start = part["start"]

        if part["phase"] == "calibrate":
            _calibrate(run, part, sends, receives, calibrate, led)
            _note(run, position, sent={"duration": 0, "colors": 0} if sends else None,
                  received={"text": None} if receives else None)
            continue

        index = part["message"]
        c._heading(f"Message {index + 1} of {run.runs}",
                   "the receiver is listening", end="\n")
        if sends:
            led.off()
            print(f"  sending    {c._paint(part['text'], 'bold')}")

        sent_note = received_note = None
        sending = receiving = None
        if receives:
            def receive():
                w._sleep_until(start)
                return receive_message()
            receiving = _in_thread(receive)
        if sends:
            def send():
                w._sleep_until(start)
                _wait_to_send(run, part, offset)
                before = getattr(led, "changes", 0)
                began = time.time()
                send_message(part["text"])
                duration = time.time() - began
                colours = getattr(led, "changes", 0) - before
                led.off()
                return duration, colours
            with w._Heartbeat(run):
                if receives:
                    sending = _in_thread(send)
                    sending.done.wait()
                else:
                    sending = _Result()
                    sending.value = send()
                    sending.finished_at = time.time()
            if sending.error is not None:
                print(c._paint(f"\n  send_message stopped with an error: "
                               f"{sending.error!r}", "red"))
                raise sending.error
            duration, colours = sending.value
            sent_note = {"duration": round(duration, 4), "colors": colours}
            print(c._paint(f"  {colours} colours in {duration:.2f} s", "dim"))
        if receives:
            got, timed_out = _await_receiver(run, receiving, sending)
            if timed_out:
                received_note = {"text": None, "timeout": True}
                print(c._paint(f"  receive_message did not return within "
                               f"{_GRACE:.0f} s after the sender was done. It has "
                               f"probably not recognised the end of the message, "
                               f"or never saw its beginning. The run stops here.",
                               "red"))
            else:
                if not isinstance(got, str):
                    print(c._paint(f"  receive_message returned {got!r}, but it has "
                                   f"to return the text it received. Counted as not "
                                   f"received.", "yellow"))
                    got = None
                received_note = {"text": got}
                print(f"  received   {c._paint('-' if got is None else got, 'bold')}")
        _note(run, position, sent=sent_note, received=received_note)
        if received_note and received_note.get("timeout"):
            raise _Stopped()


def _calibrate(run, part, sends, receives, calibrate, led):
    """As in Challenge 2: every colour once, then calibrate(readings)."""
    start, slot = part["start"], part["slot"]
    c._heading("Calibrating", "showing every colour once ")

    def show():
        for i, label in enumerate(run.labels):
            w._sleep_until(start + i * slot)
            led.set_color(*run.rgb[label])
            print(c._swatch(run.rgb[label]) or ".", end="", flush=True)
        w._sleep_until(start + len(run.labels) * slot)
        led.off()

    def measure():
        it = c._roles["receiver"].sensor.integration_time / 1000
        readings = {}
        for i, label in enumerate(run.labels):
            w._sleep_until(start + i * slot + 2 * it + 0.25)
            readings[label] = c._measure_calibration()
            if not sends:
                print(".", end="", flush=True)
        return readings

    with w._Heartbeat(run):
        _, readings = w._side_by_side(show if sends else None,
                                      measure if receives else None)
    print()
    if receives and calibrate is not None:
        calibrate(readings)


def _await_receiver(run, receiving, sending):
    """Waits for receive_message. Returns (text, timed_out).

    With the sender on this laptop, the time runs from the moment
    send_message returned. On a laptop that only receives, it asks the
    server until the other laptop reports the message as sent."""
    sender_done = sending.finished_at if sending is not None else None
    while True:
        if receiving.done.wait(_POLL):
            if receiving.error is not None:
                print(c._paint(f"\n  receive_message stopped with an error: "
                               f"{receiving.error!r}", "red"))
                raise receiving.error
            return receiving.value, False
        now = time.time()
        if sender_done is None and not run.practice:
            try:
                state = _state(run)
            except c.ServerError as error:
                print(c._paint(f"\n  {error}", "red"))
                raise _Stopped() from None
            if "sent" in state.get("done", ()):
                sender_done = now
        if sender_done is not None and now - sender_done > _GRACE:
            return None, True


def _note(run, position, sent=None, received=None):
    """Tells the server (or, in a practice run, this module) that the part
    is done on this laptop, and waits until the other side is done too."""
    for kind, note in (("sent", sent), ("received", received)):
        if note is None:
            continue
        role = "sender" if kind == "sent" else "receiver"
        c._roles[role]._log.write(f"listen_{kind}", run=run.id, position=position,
                                  **note)
        if run.practice:
            if position > 0 and kind == "sent":
                run.durations.append(note["duration"])
                run.colours.append(note["colors"])
            if position > 0 and kind == "received":
                run.received.append(note["text"])
            continue
        c._api("POST", f"/api/runs/{run.id}/{kind}",
               {"role": run.role, "position": position, **note})
    if not run.practice:
        state = c._wait(run, lambda s: s["state"] != "running"
                        or s["position"] > position, "the other laptop")
        if state["state"] == "done":
            run.state = state


# --- The result -------------------------------------------------------------------

def _report(run):
    if run.practice:
        sequence = run.sequence
        received = run.received + [None] * (len(sequence) - len(run.received))
        durations, colours = run.durations, run.colours
    else:
        state = getattr(run, "state", None) or c._api(
            "GET", f"/api/runs/{run.id}?role={run.role}")
        if state.get("state") != "done":
            print(c._paint("The run did not finish.", "red"))
            return {"hits": 0, "messages": run.runs, "practice": False}
        sequence, received = state["sequence"], state["received"]
        durations, colours = state["durations"], state["colors"]
    print()
    hits = 0
    for i, sent in enumerate(sequence):
        got = received[i] if i < len(received) else None
        right = sent == got
        hits += right
        mark = (c._paint("ok", "green") if right else
                c._paint("NOT RECEIVED", "red", "bold") if got is None else
                c._paint("MISTAKE", "red", "bold"))
        took = f"{durations[i]:.2f} s" if i < len(durations) else ""
        print(f"  {i + 1}  sent      {sent}")
        print(f"     received  {w._marked(sent, got)}   {mark}   {took}")
    total = sum(durations)
    chars = sum(len(s) for s in sequence[:len(durations)])
    symbols = len(run.labels)
    rates = {}
    if total > 0 and len(durations) == len(sequence):
        symbol_rate = sum(colours) / total
        rates = {"chars_per_s": round(chars / total, 2),
                 "symbols_per_s": round(symbol_rate, 2),
                 "bits_per_s": round(symbol_rate * math.log2(symbols), 2)}
    perfect = hits == len(sequence)
    kind = "Practice run" if run.practice else "Result"
    line = f"{kind}: {hits} of {len(sequence)} messages without a mistake"
    if rates:
        line += (f", {rates['chars_per_s']:.2f} characters per second "
                 f"({rates['symbols_per_s']:.2f} colours per second, "
                 f"{rates['bits_per_s']:.2f} bit per second with {symbols} colours)")
    print(c._paint(line + ".", "bold", "green" if perfect else "red"))
    if not perfect:
        _hint(sequence, received)
        if getattr(run, "interop", None):
            print(c._paint("In the interop test, a mistake can sit in the "
                           "specification as well as in the code. Compare the "
                           "example in section 8 with what the receiver read, "
                           "and ask the other team.", "yellow"))
    if run.practice:
        print(c._paint("This was a practice run; it does not count.", "yellow"))
    elif perfect and len(sequence) < 3:
        print(c._paint("Only runs with 3 messages count for the challenge.", "yellow"))
    return {"hits": hits, "messages": len(sequence), "sequence": sequence,
            "received": received, "durations": durations, **rates,
            "practice": run.practice}


def _hint(sequence, received):
    """What the mistakes suggest."""
    pairs = [(s, r) for s, r in zip(sequence, received)]
    if any(r is None for _, r in pairs):
        print(c._paint("A message was not received at all: receive_message did not "
                       "return in time. Does your receiver recognise the END of a "
                       "message? And does it notice the beginning, even after a "
                       "long pause?", "yellow"))
    if any(r == "" for _, r in pairs):
        print(c._paint("receive_message returned an empty text: it stopped before "
                       "the message began. Does your receiver wait until it sees "
                       "the beginning?", "yellow"))
    if any(r and r != s and s.endswith(r) for s, r in pairs):
        print(c._paint("The beginning of a message is missing: the receiver started "
                       "reading too late, or took a part of the message for its "
                       "beginning.", "yellow"))
    if any(r and r != s and r.startswith(s) for s, r in pairs):
        print(c._paint("There is extra text at the end: the receiver did not "
                       "recognise the end in time and kept reading.", "yellow"))
    if any(r is not None and r != s and len(r) == len(s) for s, r in pairs):
        print(c._paint("Single characters came out wrong: colours were mixed up. "
                       "Try a slower SYMBOL_RATE, or look at the calibration.",
                       "yellow"))
    elif any(r and r != s and not s.endswith(r) and not r.startswith(s)
             for s, r in pairs):
        print(c._paint("Characters went missing or appeared twice in the middle: "
                       "sender and receiver lost the beat. That points to timing.",
                       "yellow"))
