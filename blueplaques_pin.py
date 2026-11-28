#!/usr/bin/env python3
"""
Post the four-post "about this account" thread on @blueplaques.bsky.social and
pin its first post. A one-off, modelled on ~/Scripts/pin_bot_posts.py.

Refuses an account that already has something pinned unless --replace is
given, because replacing deletes the old thread and that is a decision, not a
default. The first thread (6 October 2026, London only) was replaced on 28
November 2026, his call, when the account went U.K.-wide.

Defaults to a DRY RUN and needs --post, the reverse of the scheduled poster:
this is a hand-run, irreversible public write.

Usage:
    python3 blueplaques_pin.py           # print the thread, post nothing
    python3 blueplaques_pin.py --post    # post it and pin the first post
    python3 blueplaques_pin.py --post --replace   # delete the pinned thread first
"""

import argparse
import sys

from blueplaques_post import login

MENTION = '@stanfordc.bsky.social'
THREAD = [
    'This account posts a U.K. blue plaque twice a day, London and the rest of the country in '
    'turn, from every scheme: English Heritage, councils, civic societies and local history '
    'groups. 🧵',
    'Photographs come from Wikimedia Commons and Geograph, and all are freely licensed: '
    'public domain, CC0, CC BY or CC BY-SA. Each post names the photographer and links to the '
    'photo’s own page, where the licence is set out in full.',
    'The alt text is the plaque’s inscription, read from the photograph by A.I. A plaque is '
    'posted only when the model’s two readings of it agree word for word. London addresses come '
    'from the photographers’ notes on Commons; the rest from Open Plaques, whose record each post '
    'links.',
    'Not affiliated with English Heritage, Open Plaques or any plaque scheme. Spotted a mistake? '
    'Reply to the post. Run by ' + MENTION,
]


def build_text(client, text):
    from atproto import client_utils, models
    tb = client_utils.TextBuilder()
    if MENTION not in text:
        return tb.text(text)
    did = client.com.atproto.identity.resolve_handle(
        models.ComAtprotoIdentityResolveHandle.Params(handle=MENTION.lstrip('@'))).did
    before, after = text.split(MENTION, 1)
    return tb.text(before).mention(MENTION, did).text(after)


def profile_record(client):
    from atproto import models
    return client.com.atproto.repo.get_record(models.ComAtprotoRepoGetRecord.Params(
        repo=client.me.did, collection='app.bsky.actor.profile', rkey='self'))


def own_thread(client, root_uri):
    """[(uri, text)] of the account's own posts in a thread: the root and the
    chain of its own replies, so nobody else's reply is touched."""
    me = client.me.did
    node = client.get_post_thread(root_uri, depth=20).thread
    out = []
    while node is not None:
        out.append((node.post.uri, node.post.record.text))
        node = next((r for r in (node.replies or []) if getattr(r, 'post', None)
                     and r.post.author.did == me), None)
    return out


def main():
    ap = argparse.ArgumentParser(description='Post and pin the about-this-account thread.')
    ap.add_argument('--post', action='store_true', help='actually post (default: dry run)')
    ap.add_argument('--replace', action='store_true',
                    help='delete the pinned thread (its own posts only) before posting')
    args = ap.parse_args()

    for i, t in enumerate(THREAD, 1):         # every length checked before any write
        if len(t) > 300:
            sys.exit(f'Post {i} is {len(t)} characters, over 300.')
        print(f'--- {i} ({len(t)})\n{t}')
    if args.replace or not args.post:
        client = login()
        pinned = getattr(profile_record(client).value, 'pinned_post', None)
        old = own_thread(client, pinned.uri) if pinned else []
        print(f'\nPinned thread to delete: {len(old)} posts')
        for uri, text in old:
            print(f'  {uri}\n    {text[:90]}')
    if not args.post:
        print('\nDry run: nothing posted or deleted.')
        return

    from atproto import models
    client = login()
    got = profile_record(client)
    if getattr(got.value, 'pinned_post', None):
        if not args.replace:
            sys.exit(f'Already has a pinned post ({got.value.pinned_post.uri}): not replacing it.')
        for uri, _ in old:
            client.delete_post(uri)
            print('deleted', uri)

    root = parent = None
    for t in THREAD:
        reply = None
        if root:
            reply = models.AppBskyFeedPost.ReplyRef(
                root=models.ComAtprotoRepoStrongRef.Main(uri=root.uri, cid=root.cid),
                parent=models.ComAtprotoRepoStrongRef.Main(uri=parent.uri, cid=parent.cid))
        parent = client.send_post(text=build_text(client, t), reply_to=reply, langs=['en'])
        root = root or parent
        print('posted', parent.uri)

    got = profile_record(client)
    record = got.value
    record.pinned_post = models.ComAtprotoRepoStrongRef.Main(uri=root.uri, cid=root.cid)
    client.com.atproto.repo.put_record(models.ComAtprotoRepoPutRecord.Data(
        repo=client.me.did, collection='app.bsky.actor.profile', rkey='self',
        record=record, swap_record=got.cid))
    confirmed = profile_record(client).value.pinned_post
    print('pinned', confirmed.uri if confirmed else 'NOTHING: pin did not take')


if __name__ == '__main__':
    main()
