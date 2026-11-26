from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from seed_demo import load_transition_sample, restore_transition_v1, running_service
from tests.http_fixture import RehearsalCase, channel


class TestTransition(RehearsalCase):
    def transition_routing(self, *channels):
        return self.post('/routing', show=self.show, transition=True, channels=list(channels))

    def old_day(self):
        self.routing(channel('bed'), channel('mic', 'jia', gain=3), channel('room'))
        self.bind('jia')
        self.assertEqual(self.air(90, {'bed': 70, 'mic': 20, 'room': 0})['public'], 100)
        receipt = self.listen('v1-jia', tick=90)
        self.assertEqual((receipt['speaker'], receipt['sample']), ('jia', 70))
        return receipt

    def new_line(self):
        return self.transition_routing(
            channel('bed'), channel('mic', 'yi', gain=-2), channel('sting')
        )

    def test_midpoint_and_review(self):
        self.old_day()
        routed = self.new_line()
        self.assertEqual((routed['revision'], routed['from_revision']), (2, 1))
        self.assertEqual(routed['show'], self.show)
        self.assertEqual([item['name'] for item in routed['channels']], ['bed', 'mic', 'sting'])

        self.error('/air', 400, 'missing_samples', show=self.show, tick=12,
                   samples={'bed': 70, 'mic': 20, 'sting': 0})
        self.error('/routing', 409, 'transition_pending', show=self.show,
                   channels=[channel('bed', gain=2)])

        midpoint = self.air(12, {'bed': 70, 'mic': 20, 'room': 0, 'sting': 0})
        self.assertEqual((midpoint['public'], midpoint['revision'], midpoint['position']), (80, 2, 2))
        self.assertEqual(midpoint['transition'], {
            'from_revision': 1, 'to_revision': 2, 'from_weight': 0.5, 'to_weight': 0.5,
        })

        jia = self.listen('mid-jia', tick=12)
        self.assertEqual((jia['speaker'], jia['sample']), ('jia', 50))
        self.bind('yi')
        yi = self.listen('mid-yi', tick=12)
        self.assertEqual((yi['speaker'], yi['sample']), ('yi', 100))
        self.assertEqual(self.listen('mid-jia', tick=12), jia)

        new_tick = self.air(4, {'bed': 70, 'mic': 20, 'sting': 0})
        self.assertNotIn('transition', new_tick)
        self.assertEqual((new_tick['revision'], new_tick['public']), (2, 30))

        closed = self.close_show()
        reopened = self.review()
        self.assertEqual(closed, reopened)
        self.assertEqual([tick['tick'] for tick in reopened['program']], [90, 12, 4])
        self.assertEqual([tick['public'] for tick in reopened['program']], [100, 80, 30])
        entry = reopened['program'][1]
        self.assertEqual(entry['transition'], midpoint['transition'])
        self.assertEqual(entry['revision'], 2)
        self.assertEqual([item['name'] for item in entry['channels']], ['bed', 'mic', 'sting'])
        self.assertEqual([item['name'] for item in entry['from_channels']], ['bed', 'mic', 'room'])
        self.assertEqual([item['gain'] for item in entry['from_channels']], [1, 3, 1])
        self.assertNotIn('from_channels', reopened['program'][0])
        self.assertNotIn('transition', reopened['program'][0])
        self.assertEqual([receipt['request'] for receipt in reopened['receipts']],
                         ['v1-jia', 'mid-jia', 'mid-yi'])
        self.assertEqual(reopened['summary'], {'tick_count': 3, 'peak': 100})
        self.assertEqual(self.review(), closed)

    def test_routing_errors(self):
        self.error('/routing', 409, 'no_routing', show=self.show, transition=True,
                   channels=[channel('bed')])
        self.routing(channel('bed'))
        for value in (False, 1, 'true', None, []):
            with self.subTest(value=value):
                self.error('/routing', 400, 'invalid_fields', show=self.show, transition=value,
                           channels=[channel('bed')])
        self.error('/routing', 400, 'invalid_fields', show=self.show, transition=True,
                   channels=[channel('bed')], extra=0)
        self.new_line()

    def test_transition_rejected_after_close(self):
        self.old_day()
        self.new_line()
        closed = self.close_show()
        self.assertEqual([tick['tick'] for tick in closed['program']], [90])
        self.assertEqual(closed['summary'], {'tick_count': 1, 'peak': 100})
        self.error('/routing', 409, 'show_closed', show=self.show, transition=True,
                   channels=[channel('bed')])
        self.error('/air', 409, 'show_closed', show=self.show, tick=12,
                   samples={'bed': 70, 'mic': 20, 'room': 0, 'sting': 0})
        self.assertEqual(self.listen('v1-jia', tick=90)['sample'], 70)
        self.assertEqual(self.review(), closed)

    def test_rejected_air_keeps_pending_and_next_position(self):
        self.old_day()
        self.new_line()
        self.error('/air', 400, 'missing_samples', show=self.show, tick=12,
                   samples={'bed': 70})
        self.error('/air', 400, 'unknown_channel', show=self.show, tick=12,
                   samples={'bed': 70, 'mic': 20, 'room': 0, 'sting': 0, 'ghost': 1})
        self.error('/air', 400, 'invalid_sample', show=self.show, tick=12,
                   samples={'bed': 70, 'mic': 20, 'room': 0, 'sting': True})
        self.error('/air', 409, 'tick_exists', show=self.show, tick=90,
                   samples={'bed': 70, 'mic': 20, 'room': 0, 'sting': 0})
        published = self.air(12, {'bed': 70, 'mic': 20, 'room': 0, 'sting': 0})
        self.assertEqual((published['position'], published['public']), (2, 80))
        self.assertNotIn('transition', self.air(4, {'bed': 70, 'mic': 20, 'sting': 0}))

    def test_disabled_union_names_optional(self):
        self.routing(channel('bed'), channel('old', 'jia', enabled=False))
        self.transition_routing(channel('bed'), channel('new', 'yi', enabled=False))
        self.assertEqual(self.air(1, {'bed': 10})['public'], 10)
        self.routing(channel('bed'))
        self.transition_routing(channel('bed'), channel('new', 'yi', enabled=False))
        self.error('/air', 400, 'invalid_sample', show=self.show, tick=2,
                   samples={'bed': 10, 'new': 'x'})

    def test_negative_half(self):
        sample = load_transition_sample()['negative_half']
        client = self.client
        self.post('/shows', 201, show='quiet', speakers=['jia', 'yi'])
        client.post('/routing', sample['old_routing'])
        client.post('/seats/bind', sample['first_seat'])
        client.post('/routing', sample['transition_routing'])
        published = client.post('/air', sample['midpoint_tick'], 201)
        self.assertEqual(published['public'], -1)
        jia = client.post('/monitor/listen', sample['listen_jia'])
        self.assertEqual(jia['sample'], -1)
        client.post('/seats/bind', sample['handoff'])
        yi = client.post('/monitor/listen', sample['listen_yi'])
        self.assertEqual(yi['sample'], -1)

    def test_v1_database_reopens(self):
        with TemporaryDirectory(prefix='hebu-radio-v1-') as directory:
            database = Path(directory) / 'v1.sqlite3'
            restore_transition_v1(database)
            sample = load_transition_sample()['main']
            with running_service(database) as client:
                routed = client.post('/routing', sample['transition_routing'])
                self.assertEqual((routed['revision'], routed['from_revision']), (2, 1))
                client.post('/seats/bind', {'show': 'studio', 'seat': 'guest', 'speaker': 'yi'})
                fresh = client.post('/monitor/listen', {
                    'show': 'studio', 'tick': 90, 'seat': 'guest', 'request': 'v1-yi-fresh',
                })
                self.assertEqual((fresh['speaker'], fresh['sample']), ('yi', 100))
                midpoint = client.post('/air', sample['midpoint_tick'], 201)
                self.assertEqual(midpoint['public'], 80)
                self.assertEqual(client.post('/monitor/listen', sample['listen_jia'])['sample'], 50)
                client.post('/seats/bind', sample['handoff'])
                self.assertEqual(client.post('/monitor/listen', sample['listen_yi'])['sample'], 100)
                old = client.post('/monitor/listen', sample['old_listen'])
                self.assertEqual((old['speaker'], old['sample'], old['receipt']['request']),
                                 ('jia', 70, 'v1-jia'))
                closed = client.post('/shows/close', {'show': 'studio'})
                self.assertEqual([(tick['tick'], tick['public']) for tick in closed['program']],
                                 [(90, 100), (12, 80)])
            with running_service(database) as client:
                review = client.review('studio')
                self.assertEqual(review, closed)
                self.assertEqual(review['program'][1]['from_channels'][1]['gain'], 3)
