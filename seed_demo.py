import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from monitor.bindings import bind_seat
from routing.scenes import activate_scene
from show.database import apply_seed_once, open_database
from show.errors import BusinessError
from show.http import create_server, initialize_service
from show.requests import open_show_request


SAMPLE_PATH = Path(__file__).resolve().parent / 'samples' / 'rehearsal.json'
TRANSITION_SAMPLE_PATH = Path(__file__).resolve().parent / 'samples' / 'transition.json'
TRANSITION_V1_PATH = Path(__file__).resolve().parent / 'samples' / 'transition-v1.sql'


def load_sample() -> dict:
    return json.loads(SAMPLE_PATH.read_text(encoding='utf-8'))


def load_transition_sample() -> dict:
    return json.loads(TRANSITION_SAMPLE_PATH.read_text(encoding='utf-8'))


def restore_transition_v1(database: Path) -> None:
    """Rebuild the pre-transition V1 database described by the sample SQL."""
    script = TRANSITION_V1_PATH.read_text(encoding='utf-8')
    db = sqlite3.connect(database)
    try:
        db.executescript(script)
    finally:
        db.close()


def seed_database(database: Path, sample: dict | None = None) -> bool:
    seed = (load_sample() if sample is None else sample)['seed']
    initialize_service(database)

    def apply(db):
        open_show_request(db, seed['show'])
        activate_scene(db, seed['routing'])
        bind_seat(db, seed['seat'])

    with closing(open_database(database)) as db:
        return apply_seed_once(db, seed['id'], apply)


class HttpClient:
    def __init__(self, port: int):
        self.base_url = f'http://127.0.0.1:{port}'
        self.opener = build_opener(ProxyHandler({}))

    def request(self, method: str, route: str, payload: dict | None = None) -> tuple[int, dict]:
        body = None if payload is None else json.dumps(payload).encode('utf-8')
        headers = {} if body is None else {'Content-Type': 'application/json'}
        request = Request(self.base_url + route, data=body, headers=headers, method=method)
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.code, json.load(response)

    def post(self, route: str, payload: dict, status: int = 200) -> dict:
        actual_status, result = self.request('POST', route, payload)
        if actual_status != status:
            raise AssertionError(f'{route}: expected HTTP {status}, got {actual_status}: {result!r}')
        return result

    def review(self, show: str, status: int = 200) -> dict:
        actual_status, result = self.request('GET', '/review?' + urlencode({'show': show}))
        if actual_status != status:
            raise AssertionError(f'/review: expected HTTP {status}, got {actual_status}: {result!r}')
        return result


@contextmanager
def running_service(database: Path):
    with create_server(database) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        try:
            yield HttpClient(server.server_port)
        finally:
            server.shutdown()
            thread.join()


def play_workday(database: Path, sample: dict) -> dict:
    seed_database(database, sample)
    day = sample['workday']
    show = sample['seed']['show']['show']
    observed = {}
    with running_service(database) as client:
        observed['missing'] = client.post('/air', day['incomplete'], 400)
        observed['early_listen'] = client.post('/monitor/listen', day['first_receipt'], 404)
        observed['first'] = client.post('/air', day['first'], 201)
        observed['jia'] = client.post('/monitor/listen', day['first_receipt'])
        observed['routing'] = client.post('/routing', day['next_routing'])
        observed['handoff'] = client.post('/seats/bind', day['handoff'])
        observed['yi'] = client.post('/monitor/listen', day['second_receipt'])
        observed['next'] = client.post('/air', day['next_tick'], 201)
        observed['closed'] = client.post('/shows/close', {'show': show})
    with running_service(database) as client:
        observed['reopened'] = client.review(show)
        observed['jia_replay'] = client.post('/monitor/listen', day['first_receipt'])
        observed['yi_replay'] = client.post('/monitor/listen', day['second_receipt'])
    return observed


def play_transition(database: Path, sample: dict) -> dict:
    main = sample['main']
    show = main['open']['show']
    restore_transition_v1(database)
    observed = {}
    with running_service(database) as client:
        observed['old_replay'] = client.post('/monitor/listen', main['old_listen'])
        observed['routing'] = client.post('/routing', main['transition_routing'])
        observed['missing_old_send'] = client.post('/air', main['missing_old_send'], 400)
        observed['pending_routing'] = client.post('/routing', main['try_routing_while_pending'], 409)
        observed['midpoint'] = client.post('/air', main['midpoint_tick'], 201)
        observed['jia'] = client.post('/monitor/listen', main['listen_jia'])
        observed['handoff'] = client.post('/seats/bind', main['handoff'])
        observed['yi'] = client.post('/monitor/listen', main['listen_yi'])
        observed['next'] = client.post('/air', main['new_tick'], 201)
        observed['closed'] = client.post('/shows/close', main['close'])
    with running_service(database) as client:
        observed['reopened'] = client.review(show)
        observed['old_replay_after_close'] = client.post('/monitor/listen', main['old_listen'])
    return observed


def play_transition_negative_half(database: Path, sample: dict) -> dict:
    case = sample['negative_half']
    show = case['open']['show']
    observed = {}
    with running_service(database) as client:
        client.post('/shows', case['open'], 201)
        observed['old_routing'] = client.post('/routing', case['old_routing'])
        observed['seat'] = client.post('/seats/bind', case['first_seat'])
        observed['routing'] = client.post('/routing', case['transition_routing'])
        observed['midpoint'] = client.post('/air', case['midpoint_tick'], 201)
        observed['jia'] = client.post('/monitor/listen', case['listen_jia'])
        observed['handoff'] = client.post('/seats/bind', case['handoff'])
        observed['yi'] = client.post('/monitor/listen', case['listen_yi'])
    return observed


def report_workday(sample: dict, observed: dict) -> None:
    actual = {
        'errors': [observed['missing']['error'], observed['early_listen']['error']],
        'public': [observed['first']['public'], observed['next']['public']],
        'monitor': [[observed[person]['speaker'], observed[person]['sample']] for person in ('jia', 'yi')],
    }
    expected = {
        'errors': ['missing_samples', 'tick_not_published'],
        'public': [100, -80],
        'monitor': [['jia', 70], ['yi', 100]],
    }
    review = observed['reopened']
    downstream_actual = {
        'program': [
            [tick['tick'], tick['position'], tick['revision'], tick['public'], tick['channels'][0]['gain']]
            for tick in review['program']
        ],
        'summary': review['summary'],
        'receipts': [
            [receipt['request'], receipt['tick'], receipt['speaker'], receipt['sample']]
            for receipt in review['receipts']
        ],
        'same_report': observed['closed'] == review,
        'same_receipts': all(observed[person] == observed[person + '_replay'] for person in ('jia', 'yi')),
    }
    downstream_expected = {
        'program': [[12, 1, 1, 100, 1], [4, 2, 2, -80, 2]],
        'summary': {'tick_count': 2, 'peak': 100},
        'receipts': [['jia-1', 12, 'jia', 70], ['yi-1', 12, 'yi', 100]],
        'same_report': True,
        'same_receipts': True,
    }
    if actual != expected or downstream_actual != downstream_expected:
        raise AssertionError({'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
                              'downstream_actual': downstream_actual})
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v7.workday',
        'input': sample,
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': ['routing/scenes.py', 'onair/publish.py', 'onair/mix.py', 'monitor/delivery.py',
                       'monitor/receipts.py', 'review/report.py'],
        'oracle': '70 + 30 + 30 clips to 100, removing both sends leaves 70, and -40 times 2 gives -80. '
                  'First publication fixes position 1, second publication fixes position 2, and close seals both receipts.',
    }, ensure_ascii=False, sort_keys=True))


def report_transition(sample: dict, observed: dict) -> None:
    main = sample['main']
    review = observed['reopened']
    actual = {
        'routing': [observed['routing']['revision'], observed['routing']['from_revision']],
        'errors': [observed['missing_old_send']['error'], observed['pending_routing']['error']],
        'midpoint': [observed['midpoint']['public'], observed['midpoint']['transition']],
        'monitor': [[observed[person]['speaker'], observed[person]['sample']] for person in ('jia', 'yi')],
        'next': [observed['next']['public'], observed['next']['revision'], 'transition' in observed['next']],
        'old_replay': [observed['old_replay']['sample'], observed['old_replay_after_close'] == observed['old_replay']],
    }
    expected = {
        'routing': [2, 1],
        'errors': ['missing_samples', 'transition_pending'],
        'midpoint': [80, main['expected']['transition']],
        'monitor': [['jia', 50], ['yi', 100]],
        'next': [30, 2, False],
        'old_replay': [70, True],
    }
    downstream_actual = {
        'program': [
            [tick['tick'], tick['position'], tick['revision'], tick['public'],
             [channel['name'] for channel in tick['channels']],
             [channel['name'] for channel in tick.get('from_channels', [])],
             tick.get('transition')]
            for tick in review['program']
        ],
        'summary': review['summary'],
        'receipts': [[receipt['request'], receipt['tick'], receipt['speaker'], receipt['sample']]
                     for receipt in review['receipts']],
        'same_report': observed['closed'] == review,
    }
    downstream_expected = {
        'program': [
            [90, 1, 1, 100, ['bed', 'mic', 'room'], [], None],
            [12, 2, 2, 80, ['bed', 'mic', 'sting'], ['bed', 'mic', 'room'], main['expected']['transition']],
            [4, 3, 2, 30, ['bed', 'mic', 'sting'], [], None],
        ],
        'summary': {'tick_count': 3, 'peak': 100},
        'receipts': [['v1-jia', 90, 'jia', 70], ['mid-jia', 12, 'jia', 50], ['mid-yi', 12, 'yi', 100]],
        'same_report': True,
    }
    if actual != expected or downstream_actual != downstream_expected:
        raise AssertionError({'expected': expected, 'actual': actual,
                              'downstream_expected': downstream_expected,
                              'downstream_actual': downstream_actual})
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v8.transition',
        'input': main,
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': ['routing/scenes.py', 'onair/publish.py', 'onair/mix.py', 'onair/facts.py',
                       'monitor/delivery.py', 'review/timeline.py'],
        'oracle': 'Half of the old 100 and half of the new 60 gives 80. Jia keeps only the old bed '
                  '70 halved plus the new sting 0 halves at 50, while Yi owns no old send and keeps '
                  'the new bed 70 plus the old room 0 at 100. The next formal tick uses only the new '
                  'bed 70 and the new mic 20 times -2 for 30.',
    }, ensure_ascii=False, sort_keys=True))


def report_transition_negative_half(sample: dict, observed: dict) -> None:
    case = sample['negative_half']
    expected = case['expected']
    actual = {
        'public': observed['midpoint']['public'],
        'jia': observed['jia']['sample'],
        'yi': observed['yi']['sample'],
        'transition': observed['midpoint']['transition'],
    }
    if actual != {**expected, 'transition': {
        'from_revision': 1, 'to_revision': 2, 'from_weight': 0.5, 'to_weight': 0.5,
    }}:
        raise AssertionError({'expected': expected, 'actual': actual})
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v8.negative_half',
        'input': case,
        'expected': expected,
        'actual': actual,
        'code_paths': ['onair/mix.py'],
        'oracle': 'Both versions carry the same -1 sample, so the public mix is exactly -1. Each '
                  'monitor excludes its own -1 from one version only, leaving an exact -0.5 that '
                  'rounds away from zero to -1.',
    }, ensure_ascii=False, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description='Seed or demonstrate the radio rehearsal service')
    subcommands = parser.add_subparsers(dest='command', required=True)
    seed = subcommands.add_parser('seed')
    seed.add_argument('--db', required=True, type=Path)
    subcommands.add_parser('demo')
    args = parser.parse_args()
    if args.command == 'seed':
        try:
            imported = seed_database(args.db)
        except BusinessError as error:
            parser.exit(1, f'{error.code}: {error.message}\n')
        print(json.dumps({'imported': imported, 'show': load_sample()['seed']['show']['show']}))
        return
    sample = load_sample()
    with TemporaryDirectory(prefix='hebu-radio-demo-') as directory:
        observed = play_workday(Path(directory) / 'rehearsal.sqlite3', sample)
        report_workday(sample, observed)
        transition_sample = load_transition_sample()
        observed = play_transition(Path(directory) / 'transition.sqlite3', transition_sample)
        report_transition(transition_sample, observed)
        observed = play_transition_negative_half(
            Path(directory) / 'negative-half.sqlite3', transition_sample
        )
        report_transition_negative_half(transition_sample, observed)


if __name__ == '__main__':
    main()
