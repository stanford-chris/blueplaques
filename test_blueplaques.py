"""Tests for the London Blue Plaques bot's text handling. Stdlib only; the
descriptions and transcriptions are real, from the 5 October 2026 trial."""

import unittest

import plaques as P

CUBITT_DESC = ('Blue plaque erected in 1959 by London County Council at 3 Lyall Street, '
               'Belgravia, London SW1X 8DW, City of Westminster')
SEACOLE_DESC = ('"Mary Seacole 1805-1881 Jamaican nurse heroine of the Crimean War lived here" '
                'Blue plaque erected 2007 by English Heritage at 14 Soho Square, Soho, London, '
                'W1D 3QG, City of Westminster. Originally erected by the Greater London Council '
                'in 1985 at  157 George Street but removed when the area including the house was '
                'scheduled for redeveloped in 1998.')
MILTON_DESC = 'Blue plaque erected by City of London at Bow Bells House, 1 Bread Street, London EC4M 9BE'
JEROME_DESC = ('Blue plaque erected on 21st May 2014 by The Marchmont Association at '
               '32 Tavistock Place, London WC1H 9RH')


def plaque(desc, borough='Westminster', licence='CC BY-SA 4.0', artist='Spudgun67'):
    f = {'title': 'File:X.jpg', 'page': 'https://commons.wikimedia.org/wiki/File:X.jpg',
         'artist': artist, 'licence': licence, 'description': desc, 'lat': 51.5, 'lon': -0.1}
    return {'title': 'Category:X', 'borough': borough, 'files': [f]}


def pick(**kw):
    p = {'ok': True, 'verified': True, 'file': 'File:X.jpg', 'scheme_rim': 'LONDON COUNTY COUNCIL',
         'lines': ['THOMAS', 'CUBITT', '1788-1855', 'Master Builder', 'lived here'], 'extra': [],
         'prose': 'London County Council. Thomas Cubitt, 1788-1855, Master Builder, lived here.',
         'plaque': 'a round blue plaque'}
    p.update(kw)
    return p


class Descriptions(unittest.TestCase):
    def test_lcc_with_year(self):
        d = P.parse_description(CUBITT_DESC)
        self.assertEqual(d['address'], '3 Lyall Street, Belgravia, SW1X 8DW')
        self.assertEqual(d['scheme'], 'London County Council')
        self.assertEqual(d['when'], '1959')

    def test_bare_year_and_earlier_plaque(self):
        d = P.parse_description(SEACOLE_DESC)
        self.assertEqual(d['address'], '14 Soho Square, Soho, W1D 3QG')
        self.assertEqual(d['scheme'], 'English Heritage')
        self.assertEqual(d['when'], '2007')
        self.assertEqual(d['earlier'], {'scheme': 'Greater London Council', 'year': '1985',
                                        'address': '157 George Street'})

    def test_no_date(self):
        d = P.parse_description(MILTON_DESC)
        self.assertEqual(d['address'], 'Bow Bells House, 1 Bread Street, EC4M 9BE')
        self.assertEqual(d['scheme'], 'City of London')
        self.assertEqual(d['when'], '')

    def test_full_date_and_leading_the(self):
        d = P.parse_description(JEROME_DESC)
        self.assertEqual(d['scheme'], 'Marchmont Association')
        self.assertEqual(d['when'], '21 May 2014')
        self.assertEqual(d['address'], '32 Tavistock Place, WC1H 9RH')

    def test_caption_after_postcode_is_dropped(self):
        # Turing, posted 12 October 2026 with the caption still on the address.
        self.assertEqual(
            P.clean_address('2 Warrington Crescent W9 1ER. Alan Turing Code Breaker & '
                            'Pioneer of Computer Science Love Lived Here 1912-1954'),
            '2 Warrington Crescent W9 1ER')

    def test_leading_caption_is_dropped(self):
        self.assertEqual(
            P.clean_address('The English Heritage blue plaque for Edward R. Murrow at Weymouth '
                            'House, 84-94 Hallam Street, Fitzrovia, W1W 5HF in the City of Westminster.'),
            'Weymouth House, 84-94 Hallam Street, Fitzrovia, W1W 5HF')
        self.assertEqual(
            P.clean_address('Blue plaque unveiled at the basement of Wildwood, formerly the Lucky '
                            'Horseshoe Café. 184 Shaftesbury Avenue London WC2 8JB on 3rd August 2018'),
            '184 Shaftesbury Avenue WC2 8JB')

    def test_london_before_postcode_goes_but_not_in_a_name(self):
        self.assertEqual(P.clean_address('54 Frith Street London W1D 4SN. Dr. John Snow'),
                         '54 Frith Street W1D 4SN')
        self.assertEqual(P.clean_address('72 Moorgate City of London EC2M 6SE'), '72 Moorgate EC2M 6SE')
        self.assertEqual(P.clean_address('Senate House, University of London, WC1E 7HU'),
                         'Senate House, University of London, WC1E 7HU')

    def test_plaque_on_preamble_date_and_doubled_word(self):
        self.assertEqual(
            P.clean_address('Edward Westermarck blue plaque on Senate House, University of London, '
                            'London WC1E 7HU'),
            'Senate House, University of London, WC1E 7HU')
        self.assertEqual(P.clean_address('19 Park Crescent, Regents Park, London in 1981'),
                         '19 Park Crescent, Regents Park')
        self.assertEqual(
            P.clean_address('104 Cheyne Walk, Kensington and Chelsea, SW10 on 3rd July 1973'),
            '104 Cheyne Walk, Kensington and Chelsea, SW10')
        self.assertEqual(
            P.clean_address('the the Bank Junction end of Princes Street London EC2'),
            'The Bank Junction end of Princes Street EC2')

    def test_fallback_keeps_the_piece_with_the_postcode(self):
        files = [{'title': 'File:a.jpg',
                  'description': '21 Cromwell Road, South Kensington, SW7 2JB - location of blue plaque'}]
        self.assertEqual(P.best_details(files, 'File:a.jpg')['address'],
                         '21 Cromwell Road, South Kensington, SW7 2JB')

    def test_unstructured_description_gives_nothing(self):
        self.assertEqual(P.parse_description('Blue plaque dedicated to Thomas Cubitt.'), {})


class SchemeLine(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(P.scheme_line(P.parse_description(CUBITT_DESC)),
                         'London County Council plaque, put up in 1959.')
        self.assertEqual(P.scheme_line(P.parse_description(MILTON_DESC)), 'City of London plaque.')
        self.assertEqual(P.scheme_line(P.parse_description(JEROME_DESC)),
                         'Marchmont Association plaque, put up on 21 May 2014.')

    def test_seacole_history_line(self):
        self.assertEqual(P.scheme_line(P.parse_description(SEACOLE_DESC)),
                         'English Heritage, 2007. The Greater London Council’s plaque of 1985 '
                         'was at 157 George Street.')

    def test_rim_is_the_fallback(self):
        self.assertEqual(P.scheme_line({}, 'Greater London Council'), 'Greater London Council plaque.')
        self.assertEqual(P.scheme_line({}, None), '')


class Licences(unittest.TestCase):
    def test_free_licences(self):
        for lic in ('CC BY-SA 4.0', 'CC BY 2.0', 'CC0', 'Public domain'):
            self.assertTrue(P.licence_ok(lic, 'Someone'), lic)

    def test_refused(self):
        for lic in ('CC BY-NC-SA 2.0', 'CC BY-ND 2.0', '', 'All rights reserved'):
            self.assertFalse(P.licence_ok(lic, 'Someone'), lic)

    def test_attribution_needs_a_name(self):
        self.assertFalse(P.licence_ok('CC BY-SA 4.0', ''))
        self.assertFalse(P.licence_ok('CC BY-SA 4.0', 'x' * 61))
        self.assertTrue(P.licence_ok('CC0', ''))


class Transcription(unittest.TestCase):
    def test_dashes(self):
        self.assertEqual(P.normalise_dashes('1710 ~ 1778'), '1710–1778')
        self.assertEqual(P.normalise_dashes('c.1717 ~ 1791'), 'c.1717–1791')
        self.assertEqual(P.normalise_dashes('1901 - 2'), '1901–2')
        self.assertEqual(P.normalise_dashes('Horn~player'), 'Horn-player')

    def test_quotes(self):
        self.assertEqual(P.curl_quotes("Author of 'Three Men in a Boat'"), 'Author of ‘Three Men in a Boat’')
        self.assertEqual(P.curl_quotes('ARTIST\'S MODEL "Little Tich"'), 'ARTIST’S MODEL “Little Tich”')

    def test_prose_guard_accepts_recasing_and_punctuation(self):
        lines = ['GREATER LONDON COUNCIL', 'MARY', 'SEACOLE', '1805-1881', 'Jamaican Nurse',
                 'HEROINE OF THE', 'CRIMEAN WAR', 'lived here']
        self.assertTrue(P.prose_matches(lines, 'Greater London Council. Mary Seacole, 1805–1881, '
                                               'Jamaican Nurse, Heroine of the Crimean War, lived here.'))

    def test_prose_guard_refuses_an_added_or_dropped_word(self):
        lines = ['THOMAS', 'CUBITT', '1788-1855', 'Master Builder', 'lived here']
        self.assertFalse(P.prose_matches(lines, 'Thomas Cubitt, 1788–1855, the Master Builder, lived here.'))
        self.assertFalse(P.prose_matches(lines, 'Thomas Cubitt, 1788–1855, Builder, lived here.'))
        self.assertFalse(P.prose_matches(lines, 'Thomas Cubitt, 1788–1856, Master Builder, lived here.'))

    def test_none_is_not_a_word(self):
        self.assertTrue(P.prose_matches(['Raymond Chandler', 'lived here'], 'Raymond Chandler lived here.',
                                        ['', 'none']))

    def test_scheme_may_move_but_must_be_whole(self):
        lines = ['SITE OF', 'FURNIVAL’S INN']
        self.assertTrue(P.prose_matches(lines, 'The City of London. Site of Furnival’s Inn.', ['THE CITY OF LONDON']))
        self.assertTrue(P.prose_matches(lines, 'Site of Furnival’s Inn. The City of London.', ['THE CITY OF LONDON']))
        self.assertFalse(P.prose_matches(lines, 'Site of Furnival’s Inn.', ['THE CITY OF LONDON']))
        self.assertFalse(P.prose_matches(lines, 'The City. Site of Furnival’s Inn.', ['THE CITY OF LONDON']))

    def test_a_block_that_also_occurs_in_the_main_text(self):
        lines = ['designer of The Glasgow School of Art', 'worked here']
        self.assertTrue(P.prose_matches(lines, 'Designer of The Glasgow School of Art, worked here. '
                                               'The Glasgow School of Art.', ['THE GLASGOW SCHOOL OF ART']))

    def test_main_lines_must_stay_in_order(self):
        self.assertFalse(P.prose_matches(['BORN 1608', 'DIED 1674'], 'Died 1674, born 1608.'))

    def test_a_range_read_out_with_to(self):
        self.assertTrue(P.prose_matches(['stood near here', '1512-1884'], 'Stood near here from 1512 to 1884.')
                        is False)   # "from" is still an added word
        self.assertTrue(P.prose_matches(['stood near here', '1512-1884'], 'Stood near here, 1512 to 1884.'))

    def test_scheme_only_in_the_prose_is_refused(self):
        self.assertFalse(P.prose_matches(['SITE OF', 'MOOR GATE'], 'The City of London. Site of Moor Gate.', ['']))

    def test_ligatures_and_accents_fold(self):
        self.assertEqual(P.words('Anæsthesia Hägge née'), P.words('Anaesthesia Hagge nee'))

    def test_second_read_may_repeat_but_not_add(self):
        first = ['WALTHAM FOREST HERITAGE', 'Madge Gill', 'lived here']
        self.assertTrue(P.second_read_agrees(first, 'Waltham Forest Heritage Waltham Forest Madge Gill lived here'))
        self.assertFalse(P.second_read_agrees(first, 'Waltham Forest Heritage Madge Gill lived here 1890'))
        self.assertFalse(P.second_read_agrees(first, 'Waltham Forest Heritage Madge Gill'))

    def test_ampersand_reads_as_and(self):
        self.assertTrue(P.prose_matches(['Poet & Painter'], 'Poet and painter'))

    def test_alt(self):
        self.assertEqual(P.build_alt(pick()),
                         'A round blue plaque. A.I.-transcribed: “London County Council. '
                         'Thomas Cubitt, 1788–1855, Master Builder, lived here.”')

    def test_free_text_plaque_phrase_is_replaced(self):
        self.assertEqual(P.plaque_phrase('This photo shows a lovely plaque, honestly'), 'A plaque')
        self.assertEqual(P.plaque_phrase('a rectangular blue plaque in a green ceramic frame'),
                         'A rectangular blue plaque in a green ceramic frame')


class Post(unittest.TestCase):
    def test_cubitt_reads_as_approved(self):
        text = P.render(P.compose(plaque(CUBITT_DESC), pick()))
        self.assertEqual(text, '3 Lyall Street, Belgravia, SW1X 8DW\n'
                               'London County Council plaque, put up in 1959.\n'
                               '📍 Map\n\nPhoto: Spudgun67, CC BY-SA 4.0\n'
                               '#BluePlaques #London #Westminster')

    def test_links_and_tags(self):
        parts = P.compose(plaque(CUBITT_DESC, borough='Kensington and Chelsea'), pick())
        links = [(t, u) for k, t, u in parts if k == 'link']
        self.assertEqual(links[0], ('📍 Map', 'https://www.google.com/maps?q=51.5,-0.1'))
        self.assertEqual(links[1], ('Spudgun67', 'https://commons.wikimedia.org/wiki/File:X.jpg'))
        self.assertEqual([u for k, t, u in parts if k == 'tag'], ['BluePlaques', 'London', 'KensingtonAndChelsea'])

    def test_address_and_credit_are_curled(self):
        p = plaque("Blue plaque erected in 1990 by English Heritage at 3 St Mary's Road, London W5 5RA",
                   artist="Pat O'Brien")
        text = P.render(P.compose(p, pick()))
        self.assertIn('3 St Mary’s Road, W5 5RA', text)
        self.assertIn('Photo: Pat O’Brien, ', text)
        self.assertNotIn("'", text)

    def test_no_borough_no_third_tag(self):
        parts = P.compose(plaque(CUBITT_DESC, borough=None), pick())
        self.assertEqual([u for k, t, u in parts if k == 'tag'], ['BluePlaques', 'London'])

    def test_postable(self):
        self.assertTrue(P.postable(plaque(CUBITT_DESC), pick()))
        self.assertFalse(P.postable(plaque(CUBITT_DESC), pick(ok=False)))
        self.assertFalse(P.postable(plaque(CUBITT_DESC, licence='CC BY-NC 2.0'), pick()))
        self.assertFalse(P.postable(plaque(CUBITT_DESC), None))

    def test_fake_and_unofficial_plaques_are_left_out(self):
        p = plaque(CUBITT_DESC); p['title'] = 'Category:Phileas Fogg (fake blue plaque), Westminster'
        self.assertFalse(P.postable(p, pick()))
        p = plaque('Unofficial blue plaque in tribute to Rik Mayall'); self.assertFalse(P.postable(p, pick()))
        p = plaque(CUBITT_DESC + '. This is not a fake or composite.'); self.assertTrue(P.postable(p, pick()))

    def test_unverified_or_failed_second_read_is_not_posted(self):
        self.assertFalse(P.postable(plaque(CUBITT_DESC), pick(verified=False)))
        p = pick(); del p['verified']
        self.assertFalse(P.postable(plaque(CUBITT_DESC), p))


class Subjects(unittest.TestCase):
    def test_name_part(self):
        import subjects as S
        self.assertEqual(S.name_part('Category:Bertrand Russell lived here (blue plaque), Camden'), 'Bertrand Russell')
        self.assertEqual(S.name_part('Category:Randolph Caldecott blue plaque'), 'Randolph Caldecott')
        self.assertEqual(S.name_part('Category:Magic Circle founded here (blue plaque), Westminster'), 'Magic Circle')

    def test_plurals_fold_and_stopwords_drop(self):
        import subjects as S
        self.assertEqual(S.significant('Huxleys'), S.significant('Huxley'))
        self.assertEqual(S.significant('Site of St Leonard Eastcheap'), {'leonard', 'eastcheap'})

    def test_manual_source_wins_and_a_plaque_without_a_card_waits(self):
        import blueplaques_post as bp
        self.assertTrue(hasattr(bp, 'MANUAL_SOURCES'))
        src = open(bp.__file__).read()
        self.assertIn("if not cards:", src)          # the no-card-no-post gate is in the loop

    def test_plaque_years(self):
        import subjects as S
        self.assertEqual(S.plaque_years({'scheme_rim': '', 'lines': ['GEORGE', '1874 - 1935', 'ACTOR-MANAGER'],
                                         'extra': []}), {1874, 1935})


class FirstSentence(unittest.TestCase):
    """Real extracts from Wikipedia's summaries, 12 November 2026."""

    def cut(self, text):
        import subjects as S
        return S.first_sentence(text)

    def test_plain(self):
        self.assertEqual(self.cut('Edith Louisa Cavell was a British nurse. She is celebrated for treating '
                                  'wounded soldiers.'), 'Edith Louisa Cavell was a British nurse.')

    def test_abbreviations_and_initials_do_not_end_it(self):
        self.assertEqual(self.cut('St. Leonard, Eastcheap, sometimes referred to as St Leonard Milkchurch, '
                                  'was a parish church in the City of London. Of medieval origin, it was destroyed.'),
                         'St. Leonard, Eastcheap, sometimes referred to as St Leonard Milkchurch, '
                         'was a parish church in the City of London.')
        self.assertEqual(self.cut('Frank Pick Hon. RIBA was a British transport administrator. He was.'),
                         'Frank Pick Hon. RIBA was a British transport administrator.')
        self.assertEqual(self.cut('Jane Loudon, also known as Jane C. Loudon, was an English writer. She.'),
                         'Jane Loudon, also known as Jane C. Loudon, was an English writer.')

    def test_a_decade_and_world_war_i_do_end_it(self):
        self.assertEqual(self.cut("Al Bowlly was Britain's most popular singer for most of the 1930s. He recorded."),
                         "Al Bowlly was Britain's most popular singer for most of the 1930s.")
        self.assertEqual(self.cut('Harold Gillies repaired the faces of soldiers from World War I. He trained.'),
                         'Harold Gillies repaired the faces of soldiers from World War I.')

    def test_whitespace_and_length(self):
        self.assertEqual(self.cut('\nThe Pre-Raphaelite Brotherhood  (PRB) was a group. It was.'),
                         'The Pre-Raphaelite Brotherhood (PRB) was a group.')
        long = 'Randolph Caldecott was a prolific British artist ' + 'who drew a great deal, ' * 20 + 'and more.'
        out = self.cut(long)
        self.assertLessEqual(len(out), 300)
        self.assertTrue(out.endswith('…') and not out.endswith(',…'))

    def test_card_description_blank_under_a_sentence(self):
        import blueplaques_post as bp
        self.assertEqual(bp.card_description({'description': 'British nurse',
                                              'sentence': 'Edith Cavell was a British nurse.'}), '')
        self.assertEqual(bp.card_description({'description': 'A society page', 'sentence': ''}),
                         'A society page')


if __name__ == '__main__':
    unittest.main()
