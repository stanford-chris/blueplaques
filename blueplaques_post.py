#!/usr/bin/env python3
"""
Post one London blue plaque to @blueplaques.bsky.social: the address, the
scheme and year, a map link, the photo with its credit, and the inscription
as alt text.

Plaques go out in a fixed shuffled order and never twice. A plaque with no
cached pick is picked now (one model call); one whose pick failed, or which
cannot be credited or placed, is passed over for the next.

Requires the app password in the Keychain:
    security add-generic-password -a blueplaques.bsky.social -s blueplaques-bluesky -w

Usage:
    python3 blueplaques_post.py             # post one plaque
    python3 blueplaques_post.py --dry-run   # print it, post nothing, write no state
"""

import argparse
import io
import random
import subprocess
import sys
import time
from pathlib import Path

from plaques import (PICKS_FILE, STATE_FILE, USER_AGENT, agent_for, build_alt, compose, image_url,
                     load_json, load_roster, postable, render, save_json)

HANDLE = 'blueplaques.bsky.social'
KEYCHAIN_SERVICE = 'blueplaques-bluesky'
SHUFFLE_SEED = 18670122          # 22 January 1867: Byron's birthday, the year of the first plaque
MAX_IMAGE_BYTES = 950_000
SKIP_LIMIT = 25                  # plaques passed over in one run before giving up
# Wikipedia link-card replies under each post (subjects.py), built 6 October
# 2026 and held OFF until he has seen real ones: dry runs show them either way.
REPLY_CARDS = True
SUBJECTS_FILE = Path(__file__).resolve().parent / 'data' / 'subjects.json'


def keychain_password(account, service):
    r = subprocess.run(['security', 'find-generic-password', '-a', account, '-s', service, '-w'],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f'No Keychain password for {account} / {service}')
    return r.stdout.strip()


def login(retries=4):
    from atproto import Client, exceptions
    password = keychain_password(HANDLE, KEYCHAIN_SERVICE)
    last = None
    for attempt in range(retries):
        try:
            c = Client()
            c.login(HANDLE, password)
            return c
        except exceptions.NetworkError as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f'Could not log in after {retries} attempts: {last}')


def image_urls(photo):
    """Largest first. Special:FilePath renders any width, so step down until
    the photo fits under Bluesky's blob limit rather than downloading the
    original. Flickr's _b (1024) shares its secret with _c (800) and _z (640),
    so those are the steps there. Geograph has the one 640 size."""
    if photo.get('source') == 'flickr' and photo.get('image'):
        return [photo['image']] + [photo['image'].replace('_b.', f'_{s}.') for s in 'cz']
    if photo.get('image'):
        return [photo['image']]
    return [image_url(photo, width) for width in (1600, 1200, 1000, 800)]


def fetch_image(photo):
    title = photo['title']
    last = None
    for url in image_urls(photo):
        for attempt in range(3):
            r = subprocess.run(['curl', '-sL', '-A', agent_for(url), '--max-time', '60', url],
                               capture_output=True)
            if r.returncode == 0 and len(r.stdout) > 2000:
                if len(r.stdout) <= MAX_IMAGE_BYTES:
                    return r.stdout
                last = f'{len(r.stdout)} bytes at {url}'
                break
            last = f'curl exit {r.returncode}'
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f'Could not fetch {title}: {last}')


def text_builder(parts):
    from atproto import client_utils
    tb = client_utils.TextBuilder()
    for kind, text, target in parts:
        if kind == 'link':
            tb.link(text, target)
        elif kind == 'tag':
            tb.tag(text, target)
        else:
            tb.text(text)
    return tb


def order_of(plaques, state):
    """Fixed shuffled order, extended with any plaque new to the roster, so
    the sequence survives a re-harvest. Same rule as everylibrary."""
    order = [t for t in state.get('order', []) if t in plaques]
    known = set(order)
    fresh = sorted(t for t in plaques if t not in known)
    if fresh:
        random.Random(SHUFFLE_SEED + len(order)).shuffle(fresh)
        order += fresh
    state['order'] = order
    return order


def is_uk(title):
    return title.startswith('openplaques:')


def queue_of(plaques, state):
    """London and the rest of the UK alternate, his call on 28 November
    2026: after a London post the run looks first at the UK queue, and the
    reverse. Alternation is by post, not by place in the queue, so a plaque
    passed over or waiting for a card never gives two of a kind in a row.
    The other side is the fallback once one side has nothing left."""
    order = order_of(plaques, state)
    london = [t for t in order if not is_uk(t)]
    uk = [t for t in order if is_uk(t)]
    last = state['posted'][-1] if state['posted'] else ''
    return london + uk if is_uk(last) else uk + london


def main():
    ap = argparse.ArgumentParser(description='Post one London blue plaque.')
    ap.add_argument('--dry-run', action='store_true', help='print the post, post nothing')
    ap.add_argument('--only', help='dry run of this one plaque, out of turn (implies --dry-run)')
    args = ap.parse_args()
    if args.only:
        args.dry_run = True

    plaques = load_roster()
    if not plaques:
        sys.exit('No roster: run blueplaques_harvest.py first.')
    if args.only and args.only not in plaques:
        sys.exit(f'Not in the roster: {args.only}')
    picks = load_json(PICKS_FILE, {})
    state = load_json(STATE_FILE, {'posted': [], 'passed': {}, 'order': []})
    posted = set(state['posted'])
    passed = state.setdefault('passed', {})

    import blueplaques_pick as picker
    env = None
    skipped = 0
    queue = [args.only] if args.only else queue_of(plaques, state)
    for title in queue:
        if not args.only and (title in posted or title in passed):
            continue
        plaque = plaques[title]
        files = picker.candidates(plaque)
        if not files:
            if args.only:
                sys.exit('No freely licensed photo.')
            passed[title] = 'no freely licensed photo'
            skipped += 1
            continue
        pick = picks.get(title)
        if not pick or pick.get('sig') != picker.signature(files):
            env = env or picker.claude_env()
            pick, err = picker.ask(plaque, files, env)
            if err:
                # A call that could not be made says nothing about the plaque:
                # stop rather than pass it over, and let the next run retry.
                sys.exit(f'NOT POSTED: could not pick {title}: {err}')
            picks[title] = pick
            save_json(PICKS_FILE, picks)
        if pick.get('ok') and 'verified' not in pick:
            env = env or picker.claude_env()
            ok, why = picker.verify(pick, env)
            if ok is None:
                sys.exit(f'NOT POSTED: could not verify {title}: {why}')
            pick['verified'], pick['verify_reason'] = ok, why
            save_json(PICKS_FILE, picks)
        if not postable(plaque, pick):
            passed[title] = pick.get('reason') or pick.get('verify_reason') or 'not postable (credit, place or length)'
            print(f'passed over: {picker.label(title)} ({passed[title]})')
            if args.only:
                return
            skipped += 1
            if not args.dry_run:
                save_json(STATE_FILE, state)
            if skipped >= SKIP_LIMIT:
                sys.exit(f'NOT POSTED: {SKIP_LIMIT} plaques passed over in a row')
            continue
        # No card, no post (his rule, 6 October 2026). The plaque is NOT passed
        # over for good: it keeps its place and goes out once a card exists,
        # from the matcher or from manual_sources.json.
        cards = subject_cards(plaque, pick, title)
        if not cards:
            why = 'card lookup could not be made' if cards is None else 'no source yet (manual_sources.json)'
            print(f'waiting: {picker.label(title)} ({why})')
            if args.only:
                return
            skipped += 1
            if skipped >= SKIP_LIMIT:
                sys.exit(f'NOT POSTED: {SKIP_LIMIT} plaques in a row had no card')
            continue
        break
    else:
        print('Nothing left to post: every plaque has been through.')
        return

    parts = compose(plaque, pick)
    alt = build_alt(pick)
    print('-' * 60)
    print(render(parts))
    print(f'[alt] {alt}')
    print(f'[photo] {pick["file"]}')
    print(f'[plaque] {title}')
    for c in cards or []:
        print(f'[reply card] {c["title"]} | {card_description(c) or "(no description)"} | {c["url"]} | '
              f'{"Commons thumbnail" if c["thumb"] else "no image"}')
        print(f'  [reply text] {c.get("sentence") or "(none)"}')
    if cards is None:
        print('[reply card] lookup could not be made; no replies this time')
    if not REPLY_CARDS:
        print('[reply card] REPLY_CARDS is off: replies would not be posted')
    if args.dry_run:
        print('\nDry run: nothing posted, no state written.')
        return

    image = fetch_image({f['title']: f for f in plaque['files']}[pick['file']])
    from PIL import Image
    from atproto import models
    with Image.open(io.BytesIO(image)) as im:
        ratio = models.AppBskyEmbedDefs.AspectRatio(width=im.width, height=im.height)
    client = login()
    root = client.send_images(text=text_builder(parts), images=[image], image_alts=[alt],
                              image_aspect_ratios=[ratio], langs=['en'])
    # Saved BEFORE the replies, as everycarnegie's poster does: a failed reply
    # must never make the next run post the plaque again.
    state['posted'].append(title)
    save_json(STATE_FILE, state)
    print(f'Posted ({len(state["posted"])} so far).')
    if REPLY_CARDS and cards:
        try:
            post_cards(client, root, cards)
        except Exception as exc:          # the plaque is up; say so and fail the run
            sys.exit(f'Plaque posted, but a reply card failed: {type(exc).__name__}: {exc}')


MANUAL_SOURCES = Path(__file__).resolve().parent / 'manual_sources.json'


def subject_cards(plaque, pick, title):
    """Cards for the plaque's subjects. A plaque in manual_sources.json (links
    he found by hand) uses those and nothing else; otherwise the matcher's
    answer, cached per plaque. None = the lookup could not be made this time
    (not cached, so the next run tries again)."""
    import subjects
    manual = load_json(MANUAL_SOURCES, {}).get(title)
    if manual:
        cards = [subjects.card_for_url(u) for u in manual]
        return None if any(c is None for c in cards) else cards
    cache = load_json(SUBJECTS_FILE, {})
    if title in cache:
        cards = cache[title]
        if any('sentence' not in c for c in cards):
            # Cached before the reply carried the article's first sentence
            # (12 November 2026): read each card again from Wikipedia.
            fresh = [subjects.card_for_url(c['url']) if 'sentence' not in c else c for c in cards]
            if any(c is None for c in fresh):
                return None
            cache[title] = cards = fresh
            save_json(SUBJECTS_FILE, cache)
        return cards
    cards = subjects.find(plaque, pick)
    if cards is not None:
        cache[title] = cards
        save_json(SUBJECTS_FILE, cache)
    return cards


def card_description(c):
    """Blank when the reply text above the card already carries the article's
    first sentence, so the two never say the same thing (his call, 12
    November 2026)."""
    return '' if c.get('sentence') else (c.get('description') or '')


def post_cards(client, root, cards):
    """One reply per subject, each replying to the one before: the Wikipedia
    article's first sentence above its link card (no text for a page that
    is not Wikipedia)."""
    from atproto import models
    ref = lambda r: models.ComAtprotoRepoStrongRef.Main(uri=r.uri, cid=r.cid)
    parent = root
    for c in cards:
        thumb = None
        if c.get('thumb'):
            r = subprocess.run(['curl', '-sL', '-A', USER_AGENT, '--max-time', '60', c['thumb']],
                               capture_output=True)
            if r.returncode == 0 and 2000 < len(r.stdout) <= MAX_IMAGE_BYTES:
                thumb = client.upload_blob(r.stdout).blob
        embed = models.AppBskyEmbedExternal.Main(external=models.AppBskyEmbedExternal.External(
            uri=c['url'], title=c['title'], description=card_description(c), thumb=thumb))
        parent = client.send_post(text=c.get('sentence') or '', embed=embed, langs=['en'],
                                  reply_to=models.AppBskyFeedPost.ReplyRef(root=ref(root), parent=ref(parent)))
        print(f'  reply card: {c["title"]}')


if __name__ == '__main__':
    main()
