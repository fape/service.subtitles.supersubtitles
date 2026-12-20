from email.message import Message
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import unquote, urlencode
from zipfile import ZipFile

from test_movie_search import KodiHarness


SUBTITLE = b'1\r\n00:00:01,000 --> 00:00:02,000\r\nExample\r\n'


class Response(BytesIO):
    def __init__(self, data, disposition=None):
        super().__init__(data)
        self.headers = Message()
        if disposition:
            self.headers['Content-Disposition'] = disposition


def movie_zip(entries):
    data = BytesIO()
    with ZipFile(data, 'w') as archive:
        for name, payload in entries:
            archive.writestr(name, payload)
    return data.getvalue()


class MovieDownloadTests(KodiHarness):
    def movie_download(self, response=None, filename='Example.srt', subtitle_id='42', **params):
        self.responses = iter([response])
        query = {'action': 'download', 'media': 'movie', 'id': subtitle_id, 'filename': filename}
        self.invoke('?' + urlencode(dict(query, **params)))
        self.assertEqual(self.finished, [1])

    def assert_nothing_written(self):
        self.assertEqual(self.results, [])
        self.assertEqual(list(Path(self.profile.name, 'temp').glob('*')), [])

    def assert_member(self, name):
        result, = self.results
        url = result['url']
        self.assertTrue(url.startswith('archive://'))
        container, member = url[len('archive://'):].split('/', 1)
        self.assertEqual(member, name)
        archive_path = Path(unquote(container))
        self.assertTrue(archive_path.is_file())
        with ZipFile(archive_path) as archive:
            self.assertIn(member, archive.namelist())

    def test_id_only_download_sanitizes_extended_filename_and_preserves_bytes(self):
        data = SUBTITLE.replace(b'Example', 'Árvíz'.encode('latin-1'))
        self.movie_download(
            Response(data, "attachment; filename=ascii.srt; filename*=UTF-8''..%2F%C3%81rv%C3%ADz%2BDD.srt"))
        self.assertEqual(self.requests, [{'action': ['letolt'], 'felirat': ['42']}])
        result, = self.results
        path = Path(result['url'])
        self.assertEqual(path.name, 'subtitle-Árvíz+DD.srt')
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(path.parent.parent, Path(self.profile.name, 'temp'))

    def test_missing_header_uses_once_decoded_search_filename(self):
        data = ('\ufeff' + SUBTITLE.decode()).encode('utf-16-le')
        self.movie_download(Response(data), filename=r'..\Example+%20.srt')
        result, = self.results
        path = Path(result['url'])
        self.assertEqual(path.name, 'subtitle-Example+%20.srt')
        self.assertEqual(path.read_bytes(), data)

    def test_invalid_id_does_not_make_request(self):
        self.movie_download(subtitle_id='42&extra=1')
        self.assertEqual(self.requests, [])
        self.assert_nothing_written()

    def test_invalid_payloads_leave_no_output(self):
        for body in (b'', b'<html>Access denied</html>', b'random data\x00', b'error'):
            with self.subTest(body=body):
                self.finished.clear()
                self.movie_download(Response(body))
                self.assert_nothing_written()

    def test_archive_uses_nested_member_and_ignores_non_subtitles(self):
        name = 'Feliratok 1/Árvíz+2020.SRT'
        data = movie_zip([(name, SUBTITLE), ('info.nfo', b'About')])
        self.movie_download(Response(data, 'attachment; filename="Example.ZIP"'))
        self.assert_member(name)

    def test_archive_prefers_matching_release(self):
        matching = 'Example.2020.1080p.WEBRip.srt'
        data = movie_zip([('Example.2020.DVDRip.srt', SUBTITLE), (matching, SUBTITLE)])
        self.movie_download(Response(data), filename='Example.zip')
        self.assert_member(matching)

    def test_title_and_year_override_technical_release_match(self):
        correct = 'Example.2020.DVDRip.srt'
        data = movie_zip([('Example.1980.1080p.WEBRip.srt', SUBTITLE),
                          ('Other.2020.1080p.WEBRip.srt', SUBTITLE), (correct, SUBTITLE)])
        self.movie_download(Response(data), filename='Example.zip')
        self.assert_member(correct)

    def test_single_resolution_match_does_not_resolve_uncertain_archive(self):
        data = movie_zip([('Example.1080p.srt', SUBTITLE), ('Example.720p.srt', SUBTITLE)])
        self.movie_download(Response(data), filename='Example.zip')
        self.assert_nothing_written()

    def test_utf8_duplicate_is_preferred_when_valid(self):
        utf8 = 'Example.UTF-8.srt'
        data = movie_zip([('Example_ANSI.srt', SUBTITLE.replace(b'Example', bytes([225]))),
                          (utf8, SUBTITLE.replace(b'Example', 'árvíz'.encode()))])
        self.movie_download(Response(data), filename='Example.zip')
        self.assert_member(utf8)

    def test_simple_dune_filename_with_kodi_title_fallback_selects_utf8(self):
        base = 'Dune.2021.1080p.BluRay.x264.DTS-FGT'
        utf8 = base + '_UTF8.srt'
        payload = SUBTITLE.replace(b'Example', 'árvíz'.encode())
        archive = movie_zip([(base + '_ANSI.srt', SUBTITLE.replace(b'Example', bytes([225]))),
                             (utf8, payload)])
        for labels in ({'VideoPlayer.Title': 'Dune.2021'},
                       {'VideoPlayer.Title': 'Dune.2021.mkv'},
                       {'VideoPlayer.Title': 'Dűne', 'VideoPlayer.Year': '2021'}):
            with self.subTest(labels=labels):
                self.finished.clear()
                self.results.clear()
                self.path = '/video/Dune.2021.mkv'
                self.labels = labels
                self.movie_download(Response(archive, 'attachment; filename="DUNE_pt1_Hun.zip"'),
                                    filename='DUNE_pt1_Hun.zip', subtitle_id='1638629268')
                self.assert_member(utf8)
                url = self.results[0]['url']
                container = url[len('archive://'):].split('/', 1)[0]
                self.assertEqual(Path(unquote(container)).read_bytes(), archive)
                with ZipFile(unquote(container)) as saved:
                    self.assertEqual(saved.read(utf8), payload)

    def test_playing_filename_does_not_override_explicit_original_title_or_year(self):
        archive = movie_zip([('Example.2020.1080p.WEBRip.srt', SUBTITLE)])
        for labels in ({'VideoPlayer.OriginalTitle': 'Other', 'VideoPlayer.Year': '2020'},
                       {'VideoPlayer.Title': 'Other', 'VideoPlayer.Year': '2021'}):
            with self.subTest(labels=labels):
                self.finished.clear()
                self.path = '/video/Example.2020.mkv'
                self.labels = labels
                self.movie_download(Response(archive), filename='Example.zip')
                self.assert_nothing_written()

    def test_invalid_utf8_duplicate_uses_ansi_copy(self):
        ansi = 'Example_ANSI.srt'
        data = movie_zip([(ansi, SUBTITLE), ('Example_UTF8.srt', SUBTITLE + bytes([225]))])
        self.movie_download(Response(data), filename='Example.zip')
        self.assert_member(ansi)

    def test_regular_forced_and_sdh_variants(self):
        regular = 'Example.srt'
        forced = 'Example.forced.srt'
        sdh = 'Example.SDH.srt'
        data = movie_zip([(forced, SUBTITLE), (sdh, SUBTITLE), (regular, SUBTITLE)])
        for variant, name in [('regular', regular), ('forced', forced), ('sdh', sdh)]:
            with self.subTest(variant=variant):
                self.finished.clear()
                self.results.clear()
                self.movie_download(Response(data), filename='Example.zip', variant=variant)
                self.assert_member(name)

    def test_split_or_tied_archive_never_returns_a_member(self):
        for names in (['Example.CD1.srt', 'Example.CD2.srt'],
                      ['CD1/Example.srt'], ['Example.1.srt', 'Example.2.srt'],
                      ['One.srt', 'Two.srt']):
            with self.subTest(names=names):
                self.finished.clear()
                data = movie_zip([(name, SUBTITLE) for name in names])
                self.movie_download(Response(data), filename='Example.zip')
                self.assert_nothing_written()

    def test_corrupt_unsafe_and_over_limit_archives_are_rejected(self):
        valid = movie_zip([('Example.srt', SUBTITLE)])
        corrupt = valid.replace(b'Example\r\n', b'Corrupt\r\n')
        cases = [valid[:-20], corrupt, movie_zip([('../Example.srt', SUBTITLE)]),
                 movie_zip([('a/b/c/d/e/f/g/h/i.srt', SUBTITLE)]),
                 movie_zip([('%d.srt' % n, SUBTITLE) for n in range(257)])]
        for data in cases:
            with self.subTest(size=len(data)):
                self.finished.clear()
                self.movie_download(Response(data), filename='Example.zip')
                self.assert_nothing_written()

    def test_network_and_filesystem_failures_complete_directory(self):
        for error in (URLError('offline'), TimeoutError()):
            self.finished.clear()
            self.movie_download(error)
            self.assert_nothing_written()
        self.finished.clear()
        with patch('tempfile.mkdtemp', side_effect=PermissionError('read-only')):
            self.movie_download(Response(SUBTITLE))
        self.assert_nothing_written()

    def test_movie_write_failure_cleans_partial_output(self):
        real_open = open

        def fail_write(path, mode='r', *args, **kwargs):
            if mode != 'xb':
                return real_open(path, mode, *args, **kwargs)
            with real_open(path, mode) as output:
                output.write(b'partial')
            raise OSError('disk full')

        with patch('builtins.open', side_effect=fail_write):
            self.movie_download(Response(SUBTITLE))
        self.assert_nothing_written()

    def test_legacy_download_preserves_dispatch_and_url(self):
        self.labels['VideoPlayer.TVshowtitle'] = 'Example'
        self.labels['VideoPlayer.Season'] = '1'
        self.labels['VideoPlayer.Episode'] = '2'
        self.responses = iter([SUBTITLE])
        self.invoke('?action=download&id=42&filename=Example.S01E02%2Btest.srt')
        self.assertEqual(self.finished, [1])
        self.assertEqual(self.requests, [{'action': ['letolt'], 'felirat': ['42']}])
        result, = self.results
        self.assertEqual(Path(result['url']).name, 'Example.S01E02+test.srt')
        self.assertEqual(Path(result['url']).read_bytes(), SUBTITLE)
