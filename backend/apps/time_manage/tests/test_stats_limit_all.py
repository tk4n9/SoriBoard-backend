"""stats/composers|works|conductors|orchestras|soloists?limit=all: every group, in
the same order as a numeric limit, so 통계 can give a true rank past 100."""

import datetime

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from apps.time_manage.models import (
    Composer,
    Conductor,
    Music,
    Orchestra,
    Player,
    TimeInfo,
    TimeMusic,
    User,
)
from apps.time_manage.tests.test_stats import StatsRequests

RANKINGS = ("composers", "works", "conductors", "orchestras", "soloists")
QUERIES = {"works": 3}  # the others take 2
GROUPS = 120  # indexed composers, works, conductors, orchestras and players
EXTRA_PLAYS = {3: 2, 7: 1, 8: 1}  # counts 3, 2, 2 (a tie), and 1 for the rest
PROLIFIC_WORKS = 105  # one composer's works, each played once, no performers
BASE = datetime.date(2024, 3, 4)


def ranked(groups):
    """The expected order: count, then label, then id."""
    return sorted(groups, key=lambda group: (-group[1], group[0], group[2]))


class EmptyLimitAllTests(StatsRequests, APITestCase):
    def test_no_plays_give_empty_rankings(self):
        for name in RANKINGS:
            with self.subTest(name=name):
                # No works, so works reads no play dates either.
                with self.assertNumQueries(2):
                    result = self.get(name, limit="all")
                self.assertEqual(result["total_plays"], 0)
                self.assertEqual(result["labels"], [])
                self.assertEqual(result["values"], [])
                self.assertEqual(result["items"], [])


class LimitAllTests(StatsRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create(name="지기", major="음악학과", year_id="20")
        partner = User.objects.create(name="짝 지기", major="수학과", year_id="21")
        cls.mentee = User.objects.create(name="견습", major="물리학과", year_id="24")
        other_mentee = User.objects.create(
            name="다른 견습", major="화학과", year_id="24"
        )
        day = iter(range(1000))

        def play(users, mentees=(), players=(), **fields):
            info = TimeInfo.objects.create(
                date=BASE + datetime.timedelta(days=next(day)),
                time=1,
                arrival_time="09:30:00",
            )
            info.users.set(users)
            info.mentees.set(mentees)
            tm = TimeMusic.objects.create(time=info, order=1, source="CD", **fields)
            tm.players.set(players)
            return info.date

        cls.expected = {name: [] for name in RANKINGS}
        cls.mentee_expected = []  # conductors seen by the mentee's plays
        cls.dates = {}  # work id -> [first, last]
        rows = []
        for i in range(GROUPS):
            composer = Composer.objects.create(name=f"작곡가 {i:03d}")
            work = Music.objects.create(title=f"곡 {i:03d}", composer=composer)
            conductor = Conductor.objects.create(name=f"지휘자 {i:03d}")
            orchestra = Orchestra.objects.create(name=f"오케스트라 {i:03d}")
            player = Player.objects.create(name=f"연주자 {i:03d}", instrument="첼로")
            rows.append((i, composer, work, conductor, orchestra, player))
        # All first plays, then the extra plays: an extra play is a work's last.
        for i, composer, work, conductor, orchestra, player in rows:
            cls.dates[work.id] = [None, None]
        for i in [row[0] for row in rows] + sorted(
            i for i, n in EXTRA_PLAYS.items() for _ in range(n)
        ):
            _, composer, work, conductor, orchestra, player = rows[i]
            # Two users and two mentees: the include_mentees joins give four
            # rows per play, which must still count once.
            date = play(
                users=[cls.member, partner],
                mentees=[cls.mentee, other_mentee] if i % 10 else [],
                players=[player],
                music=work,
                conductor=conductor,
                orchestra=orchestra,
            )
            span = cls.dates[work.id]
            span[0] = span[0] or date
            span[1] = date
        for i, composer, work, conductor, orchestra, player in rows:
            count = 1 + EXTRA_PLAYS.get(i, 0)
            cls.expected["composers"].append((composer.name, count, composer.id))
            cls.expected["works"].append(
                (f"{composer.name} - {work.title}", count, work.id)
            )
            cls.expected["conductors"].append((conductor.name, count, conductor.id))
            cls.expected["orchestras"].append((orchestra.name, count, orchestra.id))
            cls.expected["soloists"].append((f"{player.name} (첼로)", count, player.id))
            if i % 10:
                cls.mentee_expected.append((conductor.name, count, conductor.id))

        cls.prolific = Composer.objects.create(name="바흐")
        cls.prolific_works = []
        for j in range(PROLIFIC_WORKS):
            work = Music.objects.create(title=f"곡 {j:03d}", composer=cls.prolific)
            date = play(users=[cls.member], music=work)
            cls.dates[work.id] = [date, date]
            cls.prolific_works.append((f"바흐 - 곡 {j:03d}", 1, work.id))
        cls.expected["composers"].append(("바흐", PROLIFIC_WORKS, cls.prolific.id))
        cls.expected["works"] += cls.prolific_works

        cls.expected = {name: ranked(groups) for name, groups in cls.expected.items()}
        cls.mentee_expected = ranked(cls.mentee_expected)
        cls.prolific_works = ranked(cls.prolific_works)

    def ranking(self, result):
        return [(item["name"], item["count"], item["id"]) for item in result["items"]]

    def assert_whole_ranking(self, result, expected):
        self.assertEqual(self.ranking(result), expected)
        self.assertEqual(result["labels"], [group[0] for group in expected])
        self.assertEqual(result["values"], [group[1] for group in expected])

    def test_every_ranking_answers_every_group_in_order(self):
        for name in RANKINGS:
            with self.subTest(name=name):
                result = self.get(name, limit="all")
                self.assertGreater(len(result["items"]), 100)
                self.assert_whole_ranking(result, self.expected[name])

    def test_the_first_rows_are_the_numeric_and_default_answers(self):
        for name in RANKINGS:
            with self.subTest(name=name):
                whole = self.get(name, limit="all")
                for params, size in (({"limit": 100}, 100), ({}, 15)):
                    part = self.get(name, **params)
                    self.assertEqual(len(part["items"]), size)
                    self.assertEqual(part["total_plays"], whole["total_plays"])
                    for key in ("labels", "values", "items"):
                        self.assertEqual(part[key], whole[key][:size])

    def test_every_work_keeps_its_composer_and_first_and_last_play(self):
        items = self.get("works", limit="all")["items"]
        self.assertEqual(len(items), GROUPS + PROLIFIC_WORKS)
        composers = dict(Music.objects.values_list("id", "composer_id"))
        for item in items:
            first, last = self.dates[item["id"]]
            self.assertEqual(item["composer_id"], composers[item["id"]])
            self.assertEqual(item["first_played"], str(first))
            self.assertEqual(item["last_played"], str(last))
        # The extra plays make the top work's last play later than its first.
        self.assertNotEqual(items[0]["first_played"], items[0]["last_played"])

    def test_a_composer_filter_gives_all_of_a_prolific_composers_works(self):
        params = {"composer_id": self.prolific.id}
        whole = self.get("works", limit="all", **params)
        self.assertEqual(whole["total_plays"], PROLIFIC_WORKS)
        self.assert_whole_ranking(whole, self.prolific_works)
        self.assertEqual(
            self.get("works", limit=100, **params)["items"], whole["items"][:100]
        )
        self.assertEqual(
            self.ranking(self.get("composers", limit="all", **params)),
            [("바흐", PROLIFIC_WORKS, self.prolific.id)],
        )

    def test_a_user_filter_with_mentees_counts_each_play_once(self):
        params = {"user_id": self.mentee.id, "include_mentees": "true"}
        result = self.get("conductors", limit="all", **params)
        self.assertEqual(len(result["items"]), GROUPS - GROUPS // 10)
        self.assert_whole_ranking(result, self.mentee_expected)
        self.assertEqual(result["total_plays"], sum(result["values"]))
        self.assertEqual(
            len(self.get("soloists", limit="all", **params)["items"]),
            GROUPS - GROUPS // 10,
        )

    def test_limit_all_takes_as_many_queries_as_a_numeric_limit(self):
        for name in RANKINGS:
            with self.subTest(name=name):
                with CaptureQueriesContext(connection) as capped:
                    self.get(name, limit=100)
                with self.assertNumQueries(len(capped.captured_queries)):
                    self.get(name, limit="all")
                self.assertEqual(len(capped.captured_queries), QUERIES.get(name, 2))

    def test_other_values_keep_their_old_meaning(self):
        for name in RANKINGS:
            with self.subTest(name=name):
                self.assertEqual(len(self.get(name, limit=1000)["items"]), 100)
                self.assertEqual(len(self.get(name, limit=0)["items"]), 1)
                for value in ("ALL", "All", "al", "all ", " all", "", "many"):
                    with self.subTest(limit=value):
                        self.assertEqual(len(self.get(name, limit=value)["items"]), 15)
