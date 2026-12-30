#!/usr/bin/env python3
"""Create MRC's WhatsApp message templates through the API.

The names, the parameter order and the language code all have to match what
forms/lib/whatsapp.ts sends, or the send fails at runtime rather than here.
Templates that already exist are skipped, so this is safe to re-run.

    export WHATSAPP_TOKEN=...
    python3 tools/create_templates.py [--dry]

Two rules Meta enforces that are easy to trip over:
  * a body may not start or end with {{n}} — "Leading or trailing params not
    allowed";
  * anything that reads like promotion is bounced back as INCORRECT_CATEGORY,
    so every body here is phrased as a response to something the person did.

A template name stays reserved for a while after deletion ("being deleted"),
which is why the badge is `_v2` — the original name is unusable.
"""
import json
import mimetypes
import os
import sys
import urllib.request

API = "https://graph.facebook.com/v21.0"
WABA = "1619372023218910"
APP = "2907070423002397"
LANG = "en"                      # lib/whatsapp.ts sends language code "en", not en_US
FOOTER = "MRC Landmarks, Madurai"


def call(path, payload=None, method=None, token=None, headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(f"{API}/{path}", data=data, method=method or ("POST" if data else "GET"))
    req.add_header("Authorization", f"Bearer {token}")
    if data:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read().decode() or "{}")}


def upload_sample(path, token):
    """Meta wants a real image behind an image header's example; this returns its handle."""
    size = os.path.getsize(path)
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    start = call(f"{APP}/uploads?file_length={size}&file_type={mime}", payload=None, method="POST", token=token)
    if "error" in start:
        return start
    session = start["id"]

    req = urllib.request.Request(f"{API}/{session}", data=open(path, "rb").read(), method="POST")
    req.add_header("Authorization", f"OAuth {token}")
    req.add_header("file_offset", "0")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read().decode() or "{}")}


def text_template(name, text, example, footer=True):
    components = [{"type": "BODY", "text": text, "example": {"body_text": [example]}}]
    if footer:
        components.append({"type": "FOOTER", "text": FOOTER})
    return {"name": name, "category": "UTILITY", "language": LANG, "components": components}


def templates(handle):
    return [
        # --- registration -------------------------------------------------
        # The badge goes as a link, not an image header. An IMAGE header whose
        # sample is the real badge is bounced INCORRECT_CATEGORY every time —
        # the badge reads "CHANNEL PARTNER LAUNCH EVENT", which the classifier
        # treats as promotion. A link keeps it UTILITY, and the page it opens
        # shows the same badge with a save button.
        text_template(
            "cp_registration_record",
            "Hello {{1}}, your registration with MRC Landmarks is confirmed and your unique ID is {{2}}. "
            "Your registration record is here: {{3}} — please have it with you when you visit us.",
            ["Rajesh Kumar", "MRC-CP-008", "https://forms.mrclandmarks.com/badge/MRC-CP-008"],
        ),
        text_template(
            "cp_form_link",
            "Hello {{1}}, your registration is confirmed. To complete your MRC Landmarks channel partner "
            "application, please fill in your details at {{2}} — it takes two minutes.",
            ["Rajesh Kumar", "https://forms.mrclandmarks.com/cp/MRC-CP-008"],
        ),

        # --- channel partner programme ------------------------------------
        text_template(
            "cp_application_received",
            "Hello {{1}}, we have received your MRC Landmarks channel partner application {{2}}. "
            "Our partnerships team will review it and come back to you shortly.",
            ["Rajesh Kumar", "MRC-CP-008"],
        ),
        text_template(
            "cp_approved",
            "Hello {{1}}, your MRC Landmarks channel partner application {{2}} has been approved. You can now "
            "sign in to the partner resource centre for your kit, layout and plot details.",
            ["Rajesh Kumar", "MRC-CP-008"],
        ),

        # --- site visit ----------------------------------------------------
        text_template(
            "site_visit_confirmation",
            "Hello {{1}}, your site visit to MRC ANANTAA at Othakadai, Madurai is confirmed. Requirement: {{2}}. "
            "Budget: {{3}}. Preferred date: {{4}}. Our team will meet you at the entrance and walk you through "
            "the layout.",
            ["Rajesh Kumar", "Residential plot", "25-30 lakhs", "12 October 2026"],
        ),

        # --- enquiries (one template serves pop-up, side tab and chat) -----
        text_template(
            "enquiry_ack",
            "Hello {{1}}, thank you for your enquiry with MRC Landmarks about {{2}}. We have your details and "
            "someone from our team will call you shortly.",
            ["Rajesh Kumar", "ANANTAA, Othakadai"],
        ),

        # --- forum waitlist -------------------------------------------------
        text_template(
            "forum_waitlist",
            "Hello {{1}}, your request for early access to the MRC Forum has been received. We will let you know "
            "on this number as soon as it opens.",
            ["Rajesh Kumar"],
        ),

        # --- post-event follow-up -------------------------------------------
        # MARKETING, deliberately. A thank-you carrying project details and a
        # link is promotional however it is worded, and submitting that as
        # UTILITY is what got the badge templates rejected three times.
        {
            "name": "event_thank_you",
            "category": "MARKETING",
            "language": LANG,
            "components": [
                {"type": "BODY",
                 "text": "Thank you for visiting us at the MRC ANANTAA launch, {{1}}. It was good to meet you.\n\n"
                         "ANANTAA is 50 residential plots across 2.145 acres at Othakadai, Madurai, beside "
                         "Yanaimalai hill — DTCP approved and TNRERA registered, with 7.2 m and 9.0 m internal "
                         "roads and a tenth of the land kept as open space.\n\n"
                         "You can see the full project details, the master plan and the plot schedule here: {{2}}\n\n"
                         "If you would like to visit the site again, or have any question about a plot, reply to "
                         "this message or call us on 95144 39555.",
                 "example": {"body_text": [["Rajesh Kumar", "https://mrclandmarks.com/project-anantaa.html"]]}},
                {"type": "FOOTER", "text": FOOTER},
            ],
        },

        # --- automated health check ------------------------------------------
        # The monitor runs once a day and always sends this, working or not:
        # a message that stops arriving is itself the alarm. Phrased as a
        # service notification to the business's own staff, which is UTILITY.
        {
            "name": "system_status",
            "category": "UTILITY",
            "language": LANG,
            "components": [
                {"type": "BODY",
                 "text": "MRC Landmarks daily system check.\n\n{{1}}\n\nThis message is sent automatically. "
                         "If something is marked as a problem, please inform the technical team.",
                 "example": {"body_text": [[
                     "Everything is working. Yesterday: 4 enquiries, 2 site visits, 1 partner application. "
                     "2 people are waiting for a reply in the inbox."]]}},
                {"type": "FOOTER", "text": FOOTER},
            ],
        },

        # --- festival greeting ------------------------------------------------
        # Tamil first: these are Madurai buyers and brokers, and the greeting
        # they actually use is the Tamil one. No variables — ten of the
        # contacts have no name on file, and a template with nothing to
        # substitute is also the quickest kind to review.
        #
        # The closing line is the only one that touches the business, and it
        # does it as a wish rather than a pitch: a land company hoping you
        # spend next Deepavali in a house of your own.
        {
            "name": "diwali_2026_v2",
            "category": "MARKETING",
            "language": LANG,
            "components": [
                # No emoji in the header: Meta rejects it outright — "the message
                # header can't have any new lines, formatting characters, emojis
                # or asterisks". The lamp moves into the body instead.
                {"type": "HEADER", "format": "TEXT",
                 "text": "\u0b87\u0ba9\u0bbf\u0baf \u0ba4\u0bc0\u0baa\u0bbe\u0bb5\u0bb3\u0bbf \u0ba8\u0bb2\u0bcd\u0bb5\u0bbe\u0bb4\u0bcd\u0ba4\u0bcd\u0ba4\u0bc1\u0b95\u0bcd\u0b95\u0bb3\u0bcd"},
                {"type": "BODY",
                 "text": "\U0001fa94 Happy Diwali from all of us at MRC Landmarks \u2728\n\n"
                         "May your home be full of light, sweets and the people you love.\n\n"
                         "\u0b85\u0b9f\u0bc1\u0ba4\u0bcd\u0ba4 \u0ba4\u0bc0\u0baa\u0bbe\u0bb5\u0bb3\u0bbf \u0b89\u0b99\u0bcd\u0b95\u0bb3\u0bcd \u0b9a\u0bc6\u0bbe\u0ba8\u0bcd\u0ba4 \u0bb5\u0bc0\u0b9f\u0bcd\u0b9f\u0bbf\u0bb2\u0bcd \u0b85\u0bae\u0bc8\u0baf\u0b9f\u0bcd\u0b9f\u0bc1\u0bae\u0bcd! \U0001f3e1"},
                {"type": "FOOTER", "text": "MRC Landmarks"},
            ],
        },

        # --- festival greeting, English only ----------------------------------
        # A second ticket in the review queue. The Tamil version sat PENDING for
        # seventeen hours, almost certainly because non-Latin script and emoji
        # send a template to a human reviewer. This one says the same thing with
        # nothing to route it that way, so it should clear automatically.
        # Whichever is approved first is the one that goes out; if both clear,
        # the Tamil one wins.
        {
            "name": "diwali_2026_en",
            "category": "MARKETING",
            "language": LANG,
            "components": [
                {"type": "HEADER", "format": "TEXT", "text": "Happy Diwali from MRC Landmarks"},
                {"type": "BODY",
                 "text": "\U0001fa94 Wishing you and your family a very happy Deepavali \u2728\n\n"
                         "May your home be full of light, sweets and the people you love.\n\n"
                         "And may the next Deepavali be in a home of your own. \U0001f3e1"},
                {"type": "FOOTER", "text": "MRC Landmarks"},
            ],
        },

        # --- weekend site-visit campaign ---------------------------------------
        # The date is a parameter and the picture is supplied at send time, so
        # this one template serves every weekend: new creative, new date, no
        # fresh approval to wait on. A template with "20 December" written into
        # it would have been good for one Sunday.
        {
            "name": "anantaa_weekend_visit",
            "category": "MARKETING",
            "language": LANG,
            "components": [
                {"type": "HEADER", "format": "IMAGE", "example": {"header_handle": [handle]}},
                {"type": "BODY",
                 "text": "This Sunday, make a plan that brings you closer to owning your dream property! \U0001f3e1\n\n"
                         "Visit *ANANTAA by MRC Landmarks* \u2014 a premium plotted township in Othakadai, Madurai.\n\n"
                         "\U0001f4c5 *{{1}}*\n"
                         "\U0001f4cd *3 Mins from Madurai High Court*\n"
                         "\U0001f695 *Free Cab Available for Site Visits*\n\n"
                         "Make your weekend count!\n\n"
                         "\U0001f4de *95144 39555*\n\n"
                         "Reply *VISIT* to book your Sunday site visit.",
                 "example": {"body_text": [["Sunday, 20 December"]]}},
                {"type": "FOOTER", "text": "MRC Landmarks"},
            ],
        },

        # --- New Year greeting, carries the launch price ------------------------
        {
            "name": "anantaa_new_year_2027",
            "category": "MARKETING",
            "language": LANG,
            "components": [
                {"type": "HEADER", "format": "IMAGE", "example": {"header_handle": [handle]}},
                {"type": "BODY",
                 "text": "Happy New Year 2027!\n\n"
                         "May this be the year you own a piece of Madurai.\n\n"
                         "Warm wishes from MRC Landmarks."},
                {"type": "FOOTER", "text": "MRC Landmarks"},
            ],
        },

        # --- the launch offer ----------------------------------------------------
        # Price and deadline are parameters, not prose: the rate moves and the
        # date passes, and neither should cost another approval.
        {
            "name": "anantaa_offer_price",
            "category": "MARKETING",
            "language": LANG,
            "components": [
                {"type": "HEADER", "format": "IMAGE", "example": {"header_handle": [handle]}},
                {"type": "BODY",
                 "text": "Big dreams. A better price.\n\n"
                         "\U0001f4cd ANANTAA, Othakadai, Madurai\n"
                         "Special Offer Price: *{{1}}*\n"
                         "Valid until *{{2}}*.\n\n"
                         "\U0001f698 Free cab pickup & drop for site visits.\n"
                         "\U0001f4de 95144 39555",
                 "example": {"body_text": [["\u20b93,333/sq.ft.", "21 January 2027"]]}},
                {"type": "FOOTER", "text": "MRC Landmarks"},
            ],
        },

        # --- internal alert to the sales desk -------------------------------
        {
            "name": "lead_alert",
            "category": "UTILITY",
            "language": LANG,
            "components": [
                {"type": "BODY",
                 "text": "New enquiry received at MRC Landmarks. {{1}} Please follow up with this lead.",
                 "example": {"body_text": [["SV-006, Rajesh Kumar, 95144 39555, residential plot, 25-30 lakhs"]]}},
            ],
        },
    ]


def delete(names, token):
    """Removes templates by name. A deleted name stays reserved for a while."""
    for name in names:
        res = call(f"{WABA}/message_templates?name={name}", method="DELETE", token=token)
        print(f"{name:26} {json.dumps(res)[:160]}")


def main():
    token = os.environ.get("WHATSAPP_TOKEN")
    if not token:
        sys.exit("WHATSAPP_TOKEN is not set")

    if "--delete" in sys.argv:
        delete(sys.argv[sys.argv.index("--delete") + 1:], token)
        return

    existing = {t["name"] for t in call(f"{WABA}/message_templates?limit=100", token=token).get("data", [])}
    print("already at Meta:", ", ".join(sorted(existing)) or "(none)", "\n")

    sample = os.environ.get("SAMPLE_IMAGE")
    handle = None
    wanted = [t for t in templates("") if t["name"] not in existing]
    if any(c.get("format") == "IMAGE" for t in wanted for c in t["components"]):
        if not sample:
            sys.exit("SAMPLE_IMAGE=<path to a png/jpg> is needed for the badge template")
        up = upload_sample(sample, token)
        if "error" in up or "h" not in up:
            sys.exit("sample upload failed: " + json.dumps(up)[:400])
        handle = up["h"]
        print("sample image uploaded\n")

    for t in templates(handle or ""):
        if t["name"] in existing:
            print(f"{t['name']:26} skip (exists)")
            continue
        if "--dry" in sys.argv:
            print(f"{t['name']:26} would create")
            continue
        res = call(f"{WABA}/message_templates", t, token=token)
        print(f"{t['name']:26} {json.dumps(res)[:200]}")


if __name__ == "__main__":
    main()
