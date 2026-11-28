#!/usr/bin/env python3
"""
Set @blueplaques.bsky.social's display name and bio. A hand-run one-off,
written 28 November 2026 when the account went beyond London: "London Blue
Plaques" became "U.K. Blue Plaques" (his wording). The handle is unchanged.

Reads the current profile record and changes only those two fields, so the
avatar and banner are kept. Defaults to a DRY RUN; --post writes it.

Usage:
    python3 blueplaques_profile.py           # show old and new, change nothing
    python3 blueplaques_profile.py --post
"""

import argparse

from blueplaques_post import HANDLE, login

NAME = 'U.K. Blue Plaques'
BIO = ('A U.K. blue plaque twice a day, from every scheme. Photos from Wikimedia Commons '
       'and Geograph, credited; records from Open Plaques. Not affiliated with any of '
       'them. 🤖 Alt text is A.I.-transcribed. Run by @stanfordc.bsky.social')


def main():
    ap = argparse.ArgumentParser(description='Set the display name and bio.')
    ap.add_argument('--post', action='store_true', help='write the change (default: dry run)')
    args = ap.parse_args()
    assert len(BIO) <= 256, len(BIO)

    client = login()
    did = client.me.did
    rec = client.com.atproto.repo.get_record({'repo': did, 'collection': 'app.bsky.actor.profile',
                                              'rkey': 'self'})
    value = rec.value.model_dump(by_alias=True, exclude_none=True) if hasattr(rec.value, 'model_dump') \
        else dict(rec.value)
    print(f'name: {value.get("displayName")!r} -> {NAME!r}')
    print(f'bio:  {value.get("description")!r}\n   -> {BIO!r}')
    if not args.post:
        print('\nDry run: nothing changed.')
        return
    value.update(displayName=NAME, description=BIO)
    value['$type'] = 'app.bsky.actor.profile'
    client.com.atproto.repo.put_record({'repo': did, 'collection': 'app.bsky.actor.profile',
                                        'rkey': 'self', 'record': value, 'swapRecord': rec.cid})
    print(f'Profile of {HANDLE} updated.')


if __name__ == '__main__':
    main()
