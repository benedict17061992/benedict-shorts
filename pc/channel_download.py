"""Shared downloader selection and safe diagnostics for BenedictPlays."""
from pathlib import Path
import sys
import os

LIMIT = 'Limite de solicitações do YouTube'
LOGIN = 'YouTube pediu confirmação de login'


def runtime_dir():
    root=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'BenedictShortsEngine'
    current=root/'yt-2026.12.18.232715.dev0'
    if (current/'yt_dlp'/'__main__.py').is_file():return current
    return Path(__file__).resolve().parents[2]/'youtube_access_runtime'/'python_20261125'


def command(args):
    # Use the local Benedict Auto installation without starting its Facebook
    # publisher, cleanup or client-switching routines.
    runtime = runtime_dir()
    exe = ['yt-dlp']
    if (runtime/'yt_dlp'/'__main__.py').is_file():
        exe = [sys.executable, '-B', str(Path(__file__).resolve())]
    return exe + ['--http-chunk-size','1M','--socket-timeout','30'] + args[1:]


def reason(log):
    with log.open('rb') as f:
        f.seek(max(0,log.stat().st_size-16384))
        tail=f.read().lower()
    if b'not a bot' in tail or b'sign in to confirm' in tail:
        return LOGIN
    if b'http error 429' in tail or b'too many requests' in tail or b'rate-limit' in tail:
        return LIMIT
    if b'http error 403' in tail:
        return 'YouTube recusou a transferência (403)'
    if any(x in tail for x in (b'timed out',b'connection reset',b'getaddrinfo failed',b'network is unreachable')):
        return 'Conexão com o YouTube indisponível'
    return ''


if __name__=='__main__':
    sys.path.insert(0,str(runtime_dir()))
    import yt_dlp
    yt_dlp.main()
