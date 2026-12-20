import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.error import URLError


SERVICE = Path(__file__).resolve().parents[1] / 'service.py'


def row(subtitle_id, title='Example (2020) (1080p-WEBRip)', language='Magyar',
        filename='Example.DD+5.1.srt', localized='Példa', host=''):
    return ('<tr id="vilagit"><td><table><tr><td>Category</td></tr></table></td>'
            '<td class="lang"><small>%s</small></td>'
            '<td><div class="magyar">%s</div><div class="eredeti">%s</div></td>'
            '<td><a href="%s/index.php?action=letolt&amp;fnev=%s&amp;felirat=%s">Download</a></td></tr>'
            % (language, localized, title, host, filename, subtitle_id))


def page(rows='', next_title=None):
    pagination = ''
    if next_title:
        pagination = '<a href="/index.php?page=2&amp;tab=film&amp;search=%s">2</a>' % next_title
    return ('<table class="result"><tr><th>Title</th></tr>%s</table>%s'
            % (rows, pagination)).encode()


class KodiHarness(unittest.TestCase):
    def setUp(self):
        self.profile = tempfile.TemporaryDirectory()
        self.addCleanup(self.profile.cleanup)
        self.labels = {'VideoPlayer.OriginalTitle': 'Example', 'VideoPlayer.Title': 'Példa',
                       'VideoPlayer.Year': '2020'}
        self.media = 'movie'
        self.path = '/video/Example.2020.1080p.WEBRip.mkv'
        self.cleaned = ('Example', '2020')
        self.requests = []
        self.results = []
        self.finished = []
        self.responses = iter([])

    def invoke(self, action):
        def fetch(request, **kwargs):
            self.requests.append(parse_qs(urlsplit(request.full_url).query, keep_blank_values=True))
            response = next(self.responses)
            if isinstance(response, Exception):
                raise response
            return io.BytesIO(response) if isinstance(response, bytes) else response

        modules = {
            'xbmc': SimpleNamespace(
                LOGDEBUG=0, ISO_639_1=0, log=lambda *args, **kwargs: None,
                getInfoLabel=lambda key: self.labels.get(key, ''),
                getCleanMovieTitle=lambda path, directory: self.cleaned,
                convertLanguage=lambda *args: 'hu',
                Player=lambda: SimpleNamespace(getPlayingFile=lambda: self.path,
                    getVideoInfoTag=lambda: SimpleNamespace(getMediaType=lambda: self.media))),
            'xbmcaddon': SimpleNamespace(Addon=lambda: SimpleNamespace(
                getAddonInfo=lambda key: self.profile.name if key == 'profile' else 'addon',
                getLocalizedString=str)),
            'xbmcvfs': SimpleNamespace(translatePath=str, exists=lambda path: Path(path).exists(),
                                       mkdirs=lambda path: Path(path).mkdir()),
            'xbmcgui': SimpleNamespace(ListItem=lambda **labels: SimpleNamespace(
                **labels, setArt=lambda art: None, setProperty=lambda key, value: None)),
            'xbmcplugin': SimpleNamespace(addDirectoryItem=lambda **item: self.results.append(item),
                                         endOfDirectory=self.finished.append),
        }
        with patch.dict(sys.modules, modules), patch('urllib.request.urlopen', fetch):
            with patch.object(sys, 'argv', ['plugin://addon/', '1', action]):
                runpy.run_path(str(SERVICE), run_name='__main__')

    def search(self, *responses, languages='Hungarian'):
        self.responses = iter(responses)
        self.invoke('?action=search&languages=' + languages + '&preferredlanguage=Hungarian')
        self.assertEqual(self.finished, [1])

    def result_params(self):
        return [parse_qs(urlsplit(result['url']).query) for result in self.results]


class PlaybackSearchTests(KodiHarness):
    def test_movie_type_wins_over_episode_filename_and_stops_before_alias(self):
        self.path = '/video/Example.S01E02.mkv'
        self.search(page(row('17')))
        self.assertEqual(self.requests, [{'search': ['Example'], 'tab': ['film'],
                                         'soriSorszam': [''], 'nyelv': ['']}])
        result, = self.result_params()
        self.assertEqual(result['media'], ['movie'])
        self.assertEqual(result['filename'], ['Example.DD+5.1.srt'])

    def test_title_year_language_and_host_filtering(self):
        self.search(page(row('17') + row('18', 'Example (1990)', localized='Other')
                         + row('19', 'Example 2 (2020)', localized='Other')
                         + row('20', language='Angol') + row('21', host='https://invalid.example')
                         + row('22', language='Unknown')))
        self.assertEqual([r['id'] for r in self.result_params()], [['17']])

    def test_pagination_ranking_and_deduplication(self):
        self.search(page(row('17', 'Example (2020) (DVDRip)') + row('18', language='Angol'),
                         next_title='Example'),
                    page(row('17') + row('19', localized='Példa (szinkronoshoz)')),
                    languages='English,Hungarian')
        self.assertEqual(self.requests[1]['page'], ['2'])
        self.assertEqual([r['id'][0] for r in self.result_params()], ['17', '19', '18'])

    def test_pagination_failure_keeps_first_page(self):
        for error in (TimeoutError(), URLError('offline')):
            with self.subTest(error=error):
                self.requests.clear()
                self.results.clear()
                self.finished.clear()
                self.search(page(row('17'), next_title='Example'), error)
                self.assertEqual([r['id'] for r in self.result_params()], [['17']])
                self.assertEqual(len(self.requests), 2)

    def test_no_result_uses_localized_alias(self):
        self.search(page(), page(row('17')))
        self.assertEqual([q['search'][0] for q in self.requests], ['Example', 'Példa'])

    def test_untagged_local_movie_uses_cleaned_title_and_year(self):
        self.media = ''
        self.labels = {}
        self.cleaned = ("L'été d'Ádám", '2020')
        self.search(page(row('17', "L'été d'Ádám (2020)")))
        self.assertEqual(self.requests[0]['search'], ["L'été d'Ádám"])
        self.assertEqual([r['id'] for r in self.result_params()], [['17']])

    def test_opaque_stream_without_metadata_completes_without_request(self):
        self.media = ''
        self.labels = {}
        self.path = 'https://example.invalid/stream/8412'
        self.search()
        self.assertEqual(self.requests, [])
        self.assertEqual(self.results, [])

    def test_invalid_page_and_external_pagination_are_ignored(self):
        self.labels['VideoPlayer.Title'] = 'Example'
        self.search(b'<html>Unexpected response</html>')
        self.assertEqual(self.results, [])
        self.finished.clear()
        self.requests.clear()
        self.search(page(row('17')) +
                    b'<a href="https://invalid.example/index.php?page=2&amp;tab=film&amp;search=Example">2</a>')
        self.assertEqual(len(self.requests), 1)
        self.assertEqual([r['id'] for r in self.result_params()], [['17']])

    def test_unknown_year_conflicting_remakes_are_suppressed(self):
        self.labels['VideoPlayer.Year'] = ''
        self.labels['VideoPlayer.Title'] = 'Example'
        self.cleaned = ('Example', '')
        self.search(page(row('17') + row('18', 'Example (1990) (1080p-WEBRip)')))
        self.assertEqual(self.results, [])

    def test_resolution_alone_does_not_choose_a_remake(self):
        self.labels['VideoPlayer.Year'] = ''
        self.labels['VideoPlayer.Title'] = 'Example'
        self.cleaned = ('Example', '')
        self.search(page(row('17', 'Example (1980) (1080p)')
                         + row('18', 'Example (2020) (720p)', filename='Example.720p.srt')))
        self.assertEqual(self.results, [])

    def test_known_year_wins_without_release_metadata(self):
        self.search(page(row('17', 'Example (1980) (1080p-WEBRip)')
                         + row('18', 'Example (2020)', filename='Example.srt')))
        self.assertEqual([q['id'] for q in self.result_params()], [['18']])

    def test_valueless_attributes_and_conflicting_links(self):
        conflict = row('17').replace('</a></td>',
                                      '</a><a href="/index.php?action=letolt&amp;felirat=18">Other</a></td>')
        title = row('19').replace('id="vilagit"', 'class')
        self.search(page(conflict + title))
        self.assertEqual([q['id'] for q in self.result_params()], [['19']])

    def test_oversized_or_malformed_next_page_keeps_results(self):
        self.labels['VideoPlayer.Title'] = 'Example'
        for second_page in (b'x' * (1024 * 1024 + 1), b'<![invalid]>'):
            with self.subTest(size=len(second_page)):
                self.finished.clear()
                self.results.clear()
                self.requests.clear()
                self.search(page(row('17'), next_title='Example'), second_page)
                self.assertEqual([q['id'] for q in self.result_params()], [['17']])
                self.assertEqual(len(self.requests), 2)

    def test_unsupported_movie_formats_are_filtered_before_deduplication(self):
        rows = (row('17', filename='Example.1080p.WEBRip.RAR')
                + row('18', filename='Example.cBr')
                + row('17', filename='Example.srt')
                + row('19', filename='Example'))
        self.search(page(rows))
        self.assertEqual({q['filename'][0] for q in self.result_params()}, {'Example.srt', 'Example'})

    def test_compact_filename_uses_upstream_episode_fallback(self):
        self.media = ''
        self.labels = {}
        self.path = '/video/ExampleS01E02.mkv'
        self.cleaned = ('ExampleS01E02', '')
        self.search(b'[{"ID":"7","name":"Example"}]', b'[]')
        self.assertEqual(self.requests, [{'action': ['autoname'], 'nyelv': ['0'], 'term': ['Example']},
                                         {'action': ['xbmc'], 'sid': ['7'], 'ev': ['01']}])

    def test_explicit_movie_beats_compact_episode_marker(self):
        self.path = '/video/ExampleS01E02.mkv'
        self.search(page(row('17')))
        self.assertEqual(self.requests[0]['tab'], ['film'])

    def test_one_and_two_digit_specials_use_season_zero(self):
        for number in ('2', '12'):
            with self.subTest(number=number):
                self.finished.clear()
                self.results.clear()
                self.requests.clear()
                self.media = 'episode'
                self.labels.update({'VideoPlayer.TVshowtitle': 'Example', 'VideoPlayer.Season': '01',
                                    'VideoPlayer.Episode': 'S' + number})
                episode = {'fnev': 'Special.srt', 'nev': 'Example', 'language': 'magyar', 'felirat': number,
                           'feltolto': 'fixture', 'pontos_talalat': '111', 'evadpakk': '0', 'ep': number}
                self.search(b'[{"ID":"7","name":"Example"}]', json.dumps([episode]).encode())
                self.assertEqual(self.requests[1]['ev'], ['0'])
                self.assertEqual([q['id'] for q in self.result_params()], [[number]])

    def test_incomplete_tagged_episode_never_searches_movies(self):
        self.media = 'episode'
        self.search()
        self.assertEqual(self.requests, [])

    def test_untagged_episode_uses_legacy_json_and_download_url(self):
        self.media = ''
        self.path = '/video/Example.1x02.mkv'
        responses = [
            [{'ID': '7', 'name': 'Example'}],
            [{'fnev': 'Example.srt', 'nev': 'Example', 'language': 'magyar', 'felirat': '17',
              'feltolto': 'fixture', 'pontos_talalat': '111', 'evadpakk': '0', 'ep': '2'}],
        ]
        self.search(*(json.dumps(response).encode() for response in responses))
        self.assertEqual(self.requests[1], {'action': ['xbmc'], 'sid': ['7'], 'ev': ['1']})
        self.assertEqual(self.result_params(), [{'action': ['download'], 'actionsortorder': ['01'],
                                                'id': ['17'], 'filename': ['Example.srt']}])


if __name__ == '__main__':
    unittest.main()
