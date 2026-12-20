# -*- coding: utf-8 -*- 

import time

start = time.time()

import os
import sys
import shutil
import unicodedata
import os.path
import re

import xbmc, xbmcvfs, xbmcaddon, xbmcgui, xbmcplugin

import json

from urllib.parse import unquote, unquote_plus, urlencode, quote_plus, quote, parse_qs, urljoin, urlsplit
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

from contextlib import closing
from html.parser import HTMLParser
from http.client import HTTPException
from email.message import Message
from email.utils import collapse_rfc2231_value
from io import BytesIO
from tempfile import mkdtemp
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

__addon__ = xbmcaddon.Addon()
__scriptid__ = __addon__.getAddonInfo('id')
__scriptname__ = __addon__.getAddonInfo('name')
__version__ = __addon__.getAddonInfo('version')
__language__ = __addon__.getLocalizedString

__cwd__ = xbmcvfs.translatePath(__addon__.getAddonInfo('path'))
__profile__ = xbmcvfs.translatePath(__addon__.getAddonInfo('profile'))
__temp__ = xbmcvfs.translatePath(os.path.join(__profile__, 'temp', ''))


BASE_URL = 'https://feliratok.eu/index.php'

TAGS = [
    'WEB-DL',
    'PROPER',
    'REPACK'
]

QUALITIES = [
    'HDTV',
    '720p',
    '1080p',
    'DVDRip',
    'BRRip',
    'BDRip',
    'WEB',
    'WEBRip'
]

RELEASERS = [
    '2HD',
    'AFG',
    'ASAP',
    'BiA',
    'DIMENSION',
    'EVOLVE',
    'FoV',
    'FQM',
    'IMMERSE',
    'KiNGS',
    'LOL',
    'REMARKABLE',
    'ORENJI',
    'TLA',

    '0SEC',
    'FLEET',
    'KILLERS',

    'AVS',
    'BATV'
    'SVA',

    'TBS'
]

HEADERS = {'User-Agent': 'xbmc subtitle plugin'}

ARCHIVE_EXTENSIONS = [
    '.zip',
    '.rar',
    '.cbr'
]

MOVIE_SUBTITLE_EXTENSIONS = ('.srt', '.ass', '.ssa', '.vtt', '.sub')
MOVIE_HTML_LIMIT = 1024 * 1024
MOVIE_DOWNLOAD_LIMIT = 16 * 1024 * 1024
MOVIE_MEMBER_LIMIT = 8 * 1024 * 1024

LANGUAGES = {
    "albán": "Albanian",
    "arab": "Arabic",
    "bolgár": "Bulgarian",
    "kínai": "Chinese",
    "horvát": "Croatian",
    "cseh": "Czech",
    "dán": "Danish",
    "holland": "Dutch",
    "angol": "English",
    "észt": "Estonian",
    "finn": "Finnish",
    "francia": "French",
    "német": "German",
    "görög": "Greek",
    "héber": "Hebrew",
    "hindi": "Hindi",
    "magyar": "Hungarian",
    "olasz": "Italian",
    "japán": "Japanese",
    "koreai": "Korean",
    "lett": "Latvian",
    "litván": "Lithuanian",
    "macedón": "Macedonian",
    "norvég": "Norwegian",
    "lengyel": "Polish",
    "portugál": "Portuguese",
    "román": "Romanian",
    "orosz": "Russian",
    "szerb": "Serbian",
    "szlovák": "Slovak",
    "szlovén": "Slovenian",
    "spanyol": "Spanish",
    "svéd": "Swedish",
    "török": "Turkish",
}

EPISODE_REGEXP = re.compile(r'S?(?P<season>\d+)([x_-]|\.)*E?(?P<episode>\d+)', re.IGNORECASE)

def recreate_tmp_dir():
    if xbmcvfs.exists(__temp__):
        try:
            fse = sys.getfilesystemencoding()
            if fse:
                debuglog("Remove %s directory with file system encoding: %s" % (__temp__, fse))
                shutil.rmtree(__temp__, ignore_errors=True)
            else:
                debuglog("Remove %s directory with out file system encoding" % __temp__)
                shutil.rmtree(__temp__, ignore_errors=True)
        except Exception as e:
            debuglog("Exception while delete %s: %s" % (__temp__, getattr(e, 'message', repr(e))))

    if not xbmcvfs.exists(__temp__):
        debuglog("Create %s directory" % __temp__)
        xbmcvfs.mkdirs(__temp__)

def normalize_string(str):
    return unicodedata.normalize('NFKD', str)


def lang_hun2eng(hunlang):
    return LANGUAGES[hunlang.lower()]


def debuglog(msg):
    xbmc.log(u"### [%s] - %s" % (__scriptid__, msg), level=xbmc.LOGDEBUG)


def send_request(params):
    url = "%s?%s" % (BASE_URL, urlencode(params))
    try:
        debuglog(url)
        request = Request(url, headers=HEADERS)
        return urlopen(request)
    except HTTPError as e:
        debuglog("HTTP Error: %s, %s" % (e.code, url))
    except URLError as e:
        debuglog("URL Error %s, %s" % (e.reason, url))
    except Exception as e:
        debuglog("Unexpected exception: %s" % getattr(e, 'message', repr(e)))

    return None


def query_data(params):
    with closing(send_request(params)) as response:
        if response:
            try:
                return json.loads(response.read())
            except ValueError as e:
                debuglog("Json Decode Error: %s" % getattr(e, 'msg', repr(e)))
            except Exception as e:
                debuglog("Unexpected exception: %s" % getattr(e, 'message', repr(e)))
    return None


def notification(id):
    xbmcgui.Dialog().notification(__scriptname__, __language__(id), os.path.join(__cwd__, "icon.png"), 2000)


def get_showids(item):
    ret = []
    pattern = r'^(?P<term>[^\(]*)(\s+\((?P<etc>\w{2,4})\))?$'
    match = re.search(pattern, item['tvshow'], re.I)
    if match:
        etc = match.group('etc')
        if etc and len(etc) == 4 and etc.isdigit():
            item['year'] = etc

        term = match.group('term')
        qparams = {'action': 'autoname', 'nyelv': '0', 'term': term}
        datas = query_data(qparams)
        if datas:
            if item['year']:
                year = str(item['year'])
                for data in datas:
                    if year in data['name']:
                        ret.append(data['ID'])
                        break
            else:
                ret = [x['ID'] for x in datas]
        if '-100x' in ret:
            ret = []

    ret.sort(reverse=True)

    return ret


def convert(item):
    ret = {'filename': item['fnev'], 'name': item['nev'].strip(), 'language_hun': item['language'], 'id': item['felirat'],
           'uploader': item['feltolto'].strip(), 'hearing': False, 'language_eng': lang_hun2eng(item['language'])}

    score = item['pontos_talalat'].count("1")
    ret['score'] = score
    ret['rating'] = str(score * 5 / 3)
    ret['sync'] = score == 5
    ret['flag'] = xbmc.convertLanguage(ret['language_eng'], xbmc.ISO_639_1)
    ret['seasonpack'] = item['evadpakk'] == '1'

    return ret


def set_param_if_filename_contains(data, params, paramname, items):
    compare = data['filename'].lower()
    for item in items:
        if item.lower() in compare:
            params[paramname] = item
            return item
    return None


def remove_duplications(items):
    ret = {}
    for item in items:
        new_item = ret.get(item['id'], item)
        if item['score'] > new_item['score']:
            new_item = item
        ret[item['id']] = new_item
    return list(ret.values())


def convert_and_filter(items, episode):
    data = [x for x in items if int(x['ep']) == int(item['episode']) or x['evadpakk'] == '1']
    data = list(map(convert, data))
    data = [x for x in data if x['language_eng'] in item['languages']]
    data = remove_duplications(data)
    return data


def search_subtitles_for_show(item, showid):
    qparams = {'action': 'xbmc', 'sid': showid, 'ev': item['season']}

    set_param_if_filename_contains(item, qparams, 'relj', TAGS)
    set_param_if_filename_contains(item, qparams, 'relf', QUALITIES)
    releaser = set_param_if_filename_contains(item, qparams, 'relr', RELEASERS)

    data = query_data(qparams)

    if not data:
        debuglog("No subtitle found for %s" % item['tvshow'])
        return None

    if type(data) is dict:
        data = list(data.values())

    searchlist = convert_and_filter(data, item['episode'])

    searchlist.sort(key=lambda x: (x['score'], x['language_eng'] == item['preferredlanguage'], x['language_eng'],
                                   releaser.lower() in x['filename'].lower() if releaser else x['filename']),
                    reverse=True)

    return searchlist


def search_subtitles(item, recursive=True):
    if not item['season'] and not item['episode']:
        debuglog("No season or episode info found for %s" % item['tvshow'])
        return None

    showids = get_showids(item)
    if not showids:
        debuglog("No ids found for %s" % item['tvshow'])
        if recursive and normalize_string(xbmc.getInfoLabel("VideoPlayer.TVshowtitle")):
            debuglog("Second try: search by filename")
            return search_subtitles(setup_tvshow_data(item, False), False)
        else:
            return None

    searchdict = {}
    for showid in showids:
        subtitles = search_subtitles_for_show(item, showid)
        if subtitles:
            avg = sum(x['score'] for x in subtitles) / float(len(subtitles))
            searchdict[(avg, showid)] = subtitles

    searchlist = []
    for key in sorted(searchdict, reverse=True):
        searchlist.extend(searchdict[key])

    return searchlist


def movie_title_key(title):
    return ' '.join(re.findall(r"[^\W_]+", unicodedata.normalize('NFKC', title).casefold()))


def movie_link_params(href):
    try:
        url = urlsplit(urljoin(BASE_URL, href))
    except ValueError:
        return {}
    if (url.scheme == 'https' and url.netloc in ('feliratok.eu', 'www.feliratok.eu')
            and url.path == '/index.php'):
        return parse_qs(url.query, keep_blank_values=True)
    return {}


class MovieResultsParser(HTMLParser):
    def __init__(self, title, page):
        super().__init__()
        self.title = title
        self.page = page
        self.table_depth = 0
        self.result_depth = None
        self.found_table = False
        self.rows = []
        self.row = None
        self.field = None
        self.next_page = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        if tag == 'table':
            self.table_depth += 1
            if 'result' in classes and self.result_depth is None:
                self.result_depth = self.table_depth
                self.found_table = True
        if tag == 'tr' and self.table_depth == self.result_depth:
            self.finish_row()
            self.row = {}
        if tag == 'a' and attrs.get('href'):
            self.handle_link(attrs['href'])
        if self.row is None or self.table_depth != self.result_depth:
            return
        if tag == 'td' and 'lang' in classes:
            self.field = 'lang'
        elif tag == 'div' and 'eredeti' in classes:
            self.field = 'original'
        elif tag == 'div' and 'magyar' in classes:
            self.field = 'localized'

    def handle_link(self, href):
        params = movie_link_params(href)
        if (params.get('tab') == ['film'] and params.get('search') == [self.title]
                and params.get('page') == [str(self.page + 1)]):
            self.next_page = urljoin(BASE_URL, href)
        ids = params.get('felirat', [])
        if (self.row is not None and self.table_depth == self.result_depth
                and params.get('action') == ['letolt'] and len(ids) == 1
                and re.fullmatch(r'[0-9]+', ids[0])):
            filename = re.search(r'(?:^|&)fnev=([^&]*)', urlsplit(href).query)
            link = (ids[0], unquote(filename.group(1)) if filename else '')
            if self.row.get('download', link) != link:
                self.row['ambiguous'] = True
            self.row['download'] = link

    def handle_data(self, data):
        if self.field and self.table_depth == self.result_depth:
            self.row[self.field] = self.row.get(self.field, '') + data

    def handle_endtag(self, tag):
        if self.table_depth == self.result_depth:
            if tag in ('td', 'div'):
                self.field = None
            if tag in ('tr', 'table'):
                self.finish_row()
            if tag == 'table':
                self.result_depth = None
        if tag == 'table':
            self.table_depth = max(0, self.table_depth - 1)

    def finish_row(self):
        if (self.row and not self.row.get('ambiguous')
                and all(self.row.get(key) for key in ('download', 'lang', 'original'))):
            self.row['id'], self.row['filename'] = self.row.pop('download')
            self.rows.append(self.row)
        self.row = None
        self.field = None


def movie_release_score(filename, release):
    sources = {'web', 'webrip', 'bluray', 'bdrip', 'brrip', 'hdtv', 'dvdrip'}
    resolutions = {'720p', '1080p', '2160p'}
    video = set(movie_title_key(filename).split())
    candidate = set(movie_title_key(release).split())
    if any(video & tags and candidate & tags and not video & candidate & tags
           for tags in (sources, resolutions)):
        return 0
    group = re.search(r'-([a-z0-9]+)(?:\.[^./]+)?$', filename, re.IGNORECASE)
    score = 2 * bool(video & candidate & sources) + bool(video & candidate & resolutions)
    if group and video & sources:
        name = group.group(1).casefold()
        if name != 'dl' and name in candidate:
            score += 2
    return score


def rank_movie_results(item, rows):
    titles = {movie_title_key(title) for title in item['movie_titles']}
    languages = {language.strip().casefold() for language in item['languages']}
    preferred = (item['preferredlanguage'] or '').strip().casefold()
    results = []
    for row in rows:
        if os.path.splitext(row.get('filename', ''))[1].lower() in ('.rar', '.cbr'):
            continue
        language = LANGUAGES.get(row['lang'].strip().casefold())
        if not language or language.casefold() not in languages:
            continue
        original = row['original'].strip()
        match = re.fullmatch(r'(.+)\s+\(((?:18|19|20)\d{2})\)(\s*\(.*\))?', original)
        title, year, release = match.groups() if match else (original, '', '')
        localized = re.sub(r'(?:\s*\((?:SubRip|szinkronoshoz|\d+CD)\))+$', '',
                           row.get('localized', '').strip(), flags=re.IGNORECASE)
        if not titles.intersection((movie_title_key(title), movie_title_key(localized))):
            continue
        if item['year'] and year and item['year'] != year:
            continue
        filename = row.get('filename') or original
        forced = bool(re.search(r'\bforced\b|\bszinkronoshoz\b',
                                filename + ' ' + row.get('localized', ''), re.IGNORECASE))
        releases = [filename] + (release.strip().strip('()').split(',') if release else [])
        score = max(movie_release_score(item['filename'], version) for version in releases)
        rank = (bool(year and year == item['year']), language.casefold() == preferred,
                not forced, score)
        results.append({'id': row['id'], 'filename': filename, 'name': title, 'year': year,
                        'language_eng': language, 'flag': xbmc.convertLanguage(language, xbmc.ISO_639_1),
                        'rating': str(min(5, score)), 'sync': False, 'seasonpack': False,
                        'rank': rank, 'score': score,
                        'variant': 'forced' if forced else movie_subtitle_variant(filename)})

    years = {result['year'] for result in results if result['year']}
    if not item['year'] and len(years) > 1:
        return []

    ordered = {}
    for result in sorted(results, key=lambda result: result['rank'], reverse=True):
        ordered.setdefault(result['id'], result)
    return list(ordered.values())


def search_movie_subtitles(item):
    # This budget limits request starts; the socket timeout is not a wall-clock deadline.
    deadline = time.monotonic() + 12
    rows = []
    for title in item['movie_titles'][:3]:
        params = {'search': title, 'soriSorszam': '', 'nyelv': '', 'tab': 'film'}
        url = '%s?%s' % (BASE_URL, urlencode(params))
        for page in range(1, 4):
            remaining = deadline - time.monotonic()
            if not url or remaining <= 0:
                break
            try:
                with urlopen(Request(url, headers=HEADERS), timeout=min(5, remaining)) as response:
                    data = response.read(MOVIE_HTML_LIMIT + 1)
            except (OSError, HTTPException) as error:
                debuglog('Movie search request failed: %s' % error)
                break
            if len(data) > MOVIE_HTML_LIMIT:
                debuglog('Movie search response exceeds size limit')
                break
            parser = MovieResultsParser(title, page)
            try:
                parser.feed(data.decode('utf-8-sig', errors='replace'))
                parser.close()
            except (AssertionError, ValueError) as error:
                debuglog('Invalid movie search HTML: %s' % error)
                break
            if not parser.found_table:
                debuglog('Unrecognized movie search response')
                break
            rows.extend(parser.rows)
            url = parser.next_page
        results = rank_movie_results(item, rows)
        if results:
            return results
        if time.monotonic() >= deadline:
            break
    return []


def search(item):
    debuglog(item)
    is_movie = 'movie_titles' in item
    subtitles_list = search_movie_subtitles(item) if is_movie else search_subtitles(item)

    if subtitles_list:
        index = 0
        for it in subtitles_list:
            index += 1
            label = it['filename']
            if is_movie and it['year']:
                label = "%s (%s)" % (label, it['year'])
            if not is_movie or it.get('uploader'):
                label = "%s [%s]" % (label, it['uploader'])

            if it['seasonpack']:
                label += (' (%s)' % (__language__(32503)))

            listitem = xbmcgui.ListItem(label=it['language_eng'],label2=label)
            listitem.setArt({'icon': it['rating'],'thumb': it['flag']})
            listitem.setProperty('sync', ('false', 'true')[it['sync']])
            listitem.setProperty('hearing_imp', ('false', 'true')[it.get('hearing', False)])

            qparams = {'action': 'download', 'actionsortorder': str(index).zfill(2), 'id': it['id'],
                       'filename': it['filename']}
            if is_movie:
                qparams['media'] = 'movie'
                if it['variant'] != 'regular':
                    qparams['variant'] = it['variant']
            url = "plugin://%s/?%s" % (__scriptid__, urlencode(qparams))

            xbmcplugin.addDirectoryItem(handle=int(sys.argv[1]), url=url, listitem=listitem, isFolder=False)


def is_archive(filename):
    if filename:
        for ext in ARCHIVE_EXTENSIONS:
            if filename.endswith(ext):
                return True
    return False


def download_file(item):
    filename = unquote_plus(item['filename']).replace(' ', '_')
    localfile = os.path.join(__temp__, filename)
    qparams = {'action': 'letolt', 'felirat': item['id']}

    with closing(send_request(qparams)) as response:
        if response:
            with open(localfile, 'wb') as fd:
                shutil.copyfileobj(response, fd)
            return localfile
    return None


def is_match(item, filename):
    for match in EPISODE_REGEXP.finditer(filename):
        season = int(item['season'])
        episode = int(item['episode'])
        fs = int(match.group('season'))
        fe = int(match.group('episode'))
        if season == fs and episode == fe:
            return True

    return False


def recursive_search(path):
    (dirs, files) = xbmcvfs.listdir(path)
    if files:
        for file in files:
            if is_match(item, file):
                return "%s/%s" % (path, file)

    if dirs:
        for dir in dirs:
            file = recursive_search("%s/%s" % (path, dir, 'utf-8'))
            if file:
                return file
    return None


def download(item):
    debuglog(item)
    subtitle = None
    downloaded = download_file(item)

    if is_archive(downloaded):
        debuglog('%s downloaded file is an archive' % downloaded)
        archive = 'archive://%s' % quote_plus(downloaded)
        subtitle = recursive_search(archive)

        if not subtitle:
            debuglog("No subtitle found by search. Open dialog from %s" % archive)
    else:
        subtitle = downloaded

    if subtitle:
        debuglog("Downloaded subtitle: %s" % subtitle)
        listitem = xbmcgui.ListItem(label=subtitle)
        xbmcplugin.addDirectoryItem(handle=int(sys.argv[1]), url=subtitle, listitem=listitem, isFolder=False)


def movie_subtitle_name(name):
    name = name.replace('\\', '/').rsplit('/', 1)[-1]
    name = re.sub(r'[<>:"|?*#\x00-\x1f\x7f]', '_', name).strip(' .')
    stem, extension = os.path.splitext(name)
    if not stem or extension.lower() not in MOVIE_SUBTITLE_EXTENSIONS + ('.zip',):
        return ''
    stem = stem.encode('utf-8', errors='replace')[:180].decode('utf-8', errors='ignore').rstrip(' .')
    return 'subtitle-' + stem + extension.lower()


def movie_attachment_name(disposition, fallback):
    headers = Message()
    if disposition:
        headers['Content-Disposition'] = disposition
    values = [value for key, value in headers.get_params(header='Content-Disposition', failobj=[])
              if key == 'filename']
    values.sort(key=lambda value: isinstance(value, tuple), reverse=True)
    for value in values + [fallback]:
        name = movie_subtitle_name(collapse_rfc2231_value(value))
        if name:
            return name
    return ''


def valid_movie_subtitle(data, extension):
    if not data or len(data) > MOVIE_MEMBER_LIMIT:
        return False
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        try:
            text = data.decode('utf-16')
        except UnicodeError:
            return False
    else:
        text = data.decode('utf-8-sig', errors='replace') if data.startswith(b'\xef\xbb\xbf') else data.decode('latin-1')
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', text):
        return False
    text = text.lstrip()
    if not text or text.startswith('<'):
        return False
    if extension == '.srt':
        return bool(re.search(r'^\s*\d+:\d{2}:\d{2}[,.]\d{3}\s+-->\s+\d+:\d{2}:\d{2}[,.]\d{3}', text, re.MULTILINE))
    if extension == '.vtt':
        return bool(re.match(r'WEBVTT(?:\s|$)', text) and '-->' in text)
    if extension in ('.ass', '.ssa'):
        return bool(re.search(r'^\[Events\]\s*$', text, re.MULTILINE | re.IGNORECASE)
                    and re.search(r'^Dialogue:', text, re.MULTILINE | re.IGNORECASE))
    return bool(re.match(r'\{\d+\}\{\d+\}[^\r\n]+', text))


def movie_subtitle_variant(filename):
    tokens = set(movie_title_key(os.path.splitext(os.path.basename(filename))[0]).split())
    if 'forced' in tokens or 'szinkronoshoz' in tokens:
        return 'forced'
    if 'sdh' in tokens or 'hi' in tokens:
        return 'sdh'
    return 'regular'


def movie_zip_members(archive):
    entries = archive.infolist()
    if (len(entries) > 256 or sum(entry.file_size for entry in entries) > 64 * 1024 * 1024
            or any(entry.file_size > MOVIE_MEMBER_LIMIT for entry in entries)):
        raise ValueError('ZIP exceeds archive limits')

    names = set()
    members = []
    for entry in entries:
        name = entry.filename.rstrip('/')
        parts = name.split('/')
        mode = (entry.external_attr >> 16) & 0o170000
        if (len(parts) > 8 or any(part in ('', '.', '..') for part in parts)
                or re.search(r'[\\:?|#\x00-\x1f\x7f]', name)
                or name in names or mode not in (0, 0o040000, 0o100000)):
            raise ValueError('Unsafe or ambiguous ZIP member')
        names.add(name)
        extension = os.path.splitext(name)[1].lower()
        if (not entry.is_dir() and parts[0] != '__MACOSX'
                and not parts[-1].startswith('.') and extension in MOVIE_SUBTITLE_EXTENSIONS):
            members.append(entry)

    if archive.testzip() is not None:
        raise ValueError('ZIP member failed CRC validation')
    return members


def release_identity(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    match = re.match(r'^(.+?)[ ._(-]+((?:18|19|20)\d{2})(?=$|[ ._)-])', stem)
    if match:
        return movie_title_key(match[1]), match[2]
    match = re.match(r'^(.+?)[ ._-]+(?:720p|1080p|2160p|web[ ._-]?dl|webrip|bluray|bdrip|brrip|dvdrip|hdtv)'
                     r'(?=$|[ ._-])', stem, re.IGNORECASE)
    return (movie_title_key(match[1]) if match else ''), ''


def select_movie_zip_member(data, filename, playing, variant):
    if not data.startswith(b'PK\x03\x04'):
        raise ValueError('Invalid ZIP payload')
    playing_title, playing_year = release_identity(playing)
    original_title = movie_title_key(xbmc.getInfoLabel('VideoPlayer.OriginalTitle'))
    wanted_titles = {original_title, movie_title_key(xbmc.getInfoLabel('VideoPlayer.Title'))}
    wanted_titles.discard('')
    if not wanted_titles and playing_title:
        wanted_titles.add(playing_title)
    year = xbmc.getInfoLabel('VideoPlayer.Year')
    wanted_year = year if re.fullmatch(r'(?:18|19|20)\d{2}', year) else playing_year

    with ZipFile(BytesIO(data)) as archive:
        members = movie_zip_members(archive)
        numbered = set()
        for entry in members:
            stem = os.path.splitext(entry.filename.replace('/', '.'))[0]
            if re.search(r'(?<![a-z0-9])(?:(?:cd|disc|disk|dvd)[ ._-]*[0-9]{1,2}'
                         r'|[0-9]{1,2}[ ._-]*of[ ._-]*[0-9]{1,2})(?![a-z0-9])'
                         r'|(?:^|[ ._-])(?:part|pt)[ ._-]*[0-9]{1,2}$', stem, re.IGNORECASE):
                raise ValueError('Multipart movie subtitle')
            number = re.fullmatch(r'(.+?)[ ._-]([1-9]\d?)', stem)
            if number:
                base = movie_title_key(number.group(1))
                if (base, number.group(2)) not in numbered and any(
                        group == base for group, _ in numbered):
                    raise ValueError('Numbered parts in movie ZIP')
                numbered.add((base, number.group(2)))

        candidates = []
        for entry in members:
            member = entry.filename
            stem, extension = os.path.splitext(os.path.basename(member))
            title, year = release_identity(member)
            # Kodi can expose a localized or filename-derived title without an original title.
            filename_match = (not original_title and title == playing_title
                              and bool(year) and year == wanted_year == playing_year)
            if (title and wanted_titles and title not in wanted_titles and not filename_match
                    or year and wanted_year and year != wanted_year):
                continue
            member_variant = movie_subtitle_variant(member)
            if variant != member_variant:
                continue
            payload = archive.read(entry)
            if not valid_movie_subtitle(payload, extension.lower()):
                continue
            encoding = re.search(r'[ ._-](ansi|utf[ ._-]?8)$', stem, re.IGNORECASE)
            base = stem[:encoding.start()] if encoding else stem
            key = (os.path.dirname(member), base.casefold(), extension.lower())
            match = movie_title_key(base) == movie_title_key(os.path.splitext(filename)[0])
            rank = (bool(year and year == wanted_year), match,
                    movie_release_score(playing, member), movie_release_score(filename, member))
            candidates.append((rank, key, encoding.group(1).lower() if encoding else '', member, payload))

        if not candidates:
            return None
        best_rank = max(candidate[0] for candidate in candidates)
        best = [candidate for candidate in candidates if candidate[0] == best_rank]
        if len(best) == 1:
            comparable = [candidate for candidate in candidates if candidate[0][:2] == best_rank[:2]]
            if len(comparable) == 1 or max(best_rank[2:]) > 1:
                return best[0][3]
            return None
        if len(best) == 2 and best[0][1] == best[1][1]:
            ansi = [candidate for candidate in best if candidate[2] == 'ansi']
            utf8 = [candidate for candidate in best if candidate[2].startswith('utf')]
            if ansi and utf8:
                try:
                    utf8[0][4].decode('utf-8-sig')
                except UnicodeError:
                    return ansi[0][3]
                return utf8[0][3]
    return None


def download_movie(params):
    subtitle_id = params.get('id', '')
    if not re.fullmatch(r'[0-9]+', subtitle_id):
        debuglog('Invalid movie subtitle ID')
        return
    filename = params.get('filename', '')
    variant = params.get('variant') or movie_subtitle_variant(filename)
    directory = None
    try:
        url = '%s?%s' % (BASE_URL, urlencode({'action': 'letolt', 'felirat': subtitle_id}))
        with urlopen(Request(url, headers=HEADERS), timeout=10) as response:
            name = movie_attachment_name(response.headers.get('Content-Disposition'), filename)
            data = response.read(MOVIE_DOWNLOAD_LIMIT + 1)

        if not name or not data or len(data) > MOVIE_DOWNLOAD_LIMIT:
            raise ValueError('Invalid movie filename or download size')
        extension = os.path.splitext(name)[1]
        member = None
        if extension == '.zip':
            playing = ''
            try:
                playing = os.path.basename(xbmc.Player().getPlayingFile())
            except RuntimeError:
                pass
            member = select_movie_zip_member(data, filename or name, playing, variant)
            if not member:
                raise ValueError('No unambiguous subtitle in movie ZIP')
        elif not valid_movie_subtitle(data, extension):
            raise ValueError('Invalid movie subtitle payload')

        profile = os.path.realpath(__profile__)
        target = os.path.realpath(__temp__)
        if target == profile or os.path.commonpath((profile, target)) != profile:
            raise ValueError('Invalid movie subtitle destination')
        recreate_tmp_dir()
        directory = mkdtemp(prefix='movie-', dir=target)
        subtitle = os.path.join(directory, name)
        with open(subtitle, 'xb') as output:
            output.write(data)
        if member:
            # libarchive treats the member path literally and decodes the archive hostname.
            subtitle = 'archive://%s/%s' % (quote(subtitle, safe=''), member)
        listitem = xbmcgui.ListItem(label=subtitle)
        xbmcplugin.addDirectoryItem(handle=int(sys.argv[1]), url=subtitle, listitem=listitem, isFolder=False)
    except (OSError, HTTPException, BadZipFile, ValueError, RuntimeError, EOFError, ZlibError) as error:
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)
        debuglog('Movie subtitle download failed: %s' % error)


def clean_movie_title(item, use_dir):
    debuglog("getCleanMovieTitle:  %s" % use_dir)
    infos = xbmc.getCleanMovieTitle(item['file_original_path'], use_dir)

    if not 'year' in item or not item['year']:
        item['year'] = infos[1]

    title_pattern = r'^(?P<title>.+)S(?P<season>\d+)E(?P<episode>\d+).*$'
    title_match = re.search(title_pattern, infos[0], re.IGNORECASE)

    if title_match:
        item['tvshow'] = title_match.group('title').strip()
        item['season'] = title_match.group('season')
        item['episode'] = title_match.group('episode')

    return infos, (title_match is not None)


def clean_title(item):
    infos, title_match = clean_movie_title(item, True)

    if not title_match:
        infos, title_match = clean_movie_title(item, False)

    return None if title_match else infos


def setup_tvshow_data(item, tryVideoPlayer=True):
    tvshow = normalize_string(xbmc.getInfoLabel("VideoPlayer.TVshowtitle"))
    if tryVideoPlayer and tvshow:
        item['tvshow'] = tvshow
        item['season'] = str(xbmc.getInfoLabel("VideoPlayer.Season"))
        item['episode'] = str(xbmc.getInfoLabel("VideoPlayer.Episode"))
    else:
        infos = clean_title(item)

        if infos:
            item['tvshow'] = infos[0]

            filename_pattern = r'^(.*)S(?P<season>\d+)E(?P<episode>\d+)(.*)$'
            filename_match = re.search(filename_pattern, item['filename'], re.IGNORECASE)

            if filename_match:
                item['season'] = filename_match.group('season')
                item['episode'] = filename_match.group('episode')

    return item


def setup_path(item):
    item['file_original_path'] = unquote(xbmc.Player().getPlayingFile())
    if item['file_original_path'].find("http") > -1:
        item['temp'] = True

    elif item['file_original_path'].find("rar://") > -1:
        item['rar'] = True
        item['file_original_path'] = os.path.dirname(item['file_original_path'][6:])

    elif item['file_original_path'].find("stack://") > -1:
        item['stack'] = True
        stackPath = item['file_original_path'].split(" , ")
        item['file_original_path'] = stackPath[0][8:]

    return item


def playback_type(player):
    try:
        return player.getVideoInfoTag().getMediaType()
    except (AttributeError, RuntimeError):
        return ''


def setup_movie_data(item):
    original = xbmc.getInfoLabel('VideoPlayer.OriginalTitle')
    localized = xbmc.getInfoLabel('VideoPlayer.Title')
    year = xbmc.getInfoLabel('VideoPlayer.Year')
    clean_title, clean_year = '', ''
    path = item['file_original_path']
    if item['filename'] and urlsplit(path).scheme.lower() not in ('http', 'https', 'plugin'):
        clean_title, clean_year = xbmc.getCleanMovieTitle(path, False)

    titles = {}
    for title in (original, localized, clean_title):
        key = movie_title_key(title)
        if key and '://' not in title and (not key.isdecimal() or title in (original, localized)):
            titles.setdefault(key, title.strip())
    item['movie_titles'] = list(titles.values())
    item['year'] = next((value for value in (year, clean_year)
                         if re.fullmatch(r'(?:18|19|20)\d{2}', value)), '')


def search_playback(item):
    player = xbmc.Player()
    media_type = playback_type(player)
    try:
        setup_path(item)
    except RuntimeError as error:
        debuglog('No playing video: %s' % error)
        return
    item['filename'] = os.path.basename(item['file_original_path'])
    show = xbmc.getInfoLabel('VideoPlayer.TVshowtitle')
    episode_match = re.search(r'(?<![\w])(?:S(?P<season>\d{1,2})E(?P<episode>\d{1,3})'
                              r'|(?P<xseason>\d{1,2})x(?P<xepisode>\d{1,3}))(?!\d)',
                              item['filename'].replace('_', '.'), re.IGNORECASE)
    if not episode_match and media_type in ('', 'video', 'episode'):
        episode_match = re.search(r'(?<=[^\W\d_])S(?P<season>\d{1,2})E(?P<episode>\d{1,3})(?=$|[ ._-])',
                                  item['filename'], re.IGNORECASE)
    if media_type == 'movie' or (media_type in ('', 'video') and not show and not episode_match):
        setup_movie_data(item)
        search(item)
    elif media_type == 'episode' or (media_type in ('', 'video') and (show or episode_match)):
        if show or (episode_match and episode_match.group('season')):
            setup_tvshow_data(item)
        if episode_match and not (item.get('season') and item.get('episode')):
            item['tvshow'] = item.get('tvshow') or re.sub(r'[._]', ' ', item['filename'][:episode_match.start()]).strip()
            item['season'] = episode_match.group('season') or episode_match.group('xseason')
            item['episode'] = episode_match.group('episode') or episode_match.group('xepisode')
        episode = item.get('episode', '')
        if re.fullmatch(r's\d+', episode, re.IGNORECASE):
            item['season'] = '0'
            item['episode'] = episode[1:]
        if item.get('tvshow') and item.get('season', '').isdigit() and item.get('episode', '').isdigit():
            search(item)


def get_params(string=""):
    param = []
    if string == "":
        paramstring = sys.argv[2]
    else:
        paramstring = string
    if len(paramstring) >= 2:
        params = paramstring
        cleanedparams = params.replace('?', '')
        if params[len(params) - 1] == '/':
            params = params[0:len(params) - 2]
        pairsofparams = cleanedparams.split('&')
        param = {}
        for i in range(len(pairsofparams)):
            splitparams = {}
            splitparams = pairsofparams[i].split('=')
            if (len(splitparams)) == 2:
                param[splitparams[0]] = splitparams[1]

    return param



debuglog("%s - %s" % (__scriptname__, __version__))
debuglog("start time %s" % (time.time() - start))

params = get_params()
is_movie_download = params.get('action') == 'download' and params.get('media') == 'movie'
if not is_movie_download:
    recreate_tmp_dir()
debuglog(params)

if params['action'] == 'search':
    item = {'temp': False, 'rar': False, 'stack': False, 'year': '',
            'languages': unquote(params['languages']).split(','),
            'preferredlanguage': params.get('preferredlanguage')}
    search_playback(item)

elif params['action'] == 'download':
    if is_movie_download:
        download_movie({key: values[0] for key, values in parse_qs(sys.argv[2].lstrip('?')).items()})
    else:
        item = {'id': params['id'], 'filename': params['filename']}
        item = setup_tvshow_data(setup_path(item))
        download(item)

elif params['action'] == 'manualsearch':
    notification(32502)

debuglog("full time %s" % (time.time() - start))

xbmcplugin.endOfDirectory(int(sys.argv[1]))
