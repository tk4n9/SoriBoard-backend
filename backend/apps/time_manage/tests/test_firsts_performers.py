"""stats/firsts/?kind=player|conductor|orchestra: the performers first played in
the club in the filtered range, for the 학기 결산's 연주자·지휘자·오케스트라 tables."""

import datetime

from rest_framework.test import APITestCase

from apps.time_manage.models import (
    Conductor,
    Orchestra,
    Player,
    Semester,
    TimeInfo,
    TimeMusic,
    User,
)
from apps.time_manage.tests.test_stats import StatsRequests

KINDS = ("player", "conductor", "orchestra")


def add_play(date, time=1, users=(), mentees=(), players=(), **fields):
    info = TimeInfo.objects.create(date=date, time=time, arrival_time="09:30:00")
    info.users.set(users)
    info.mentees.set(mentees)
    play = TimeMusic.objects.create(time=info, order=1, source="CD", **fields)
    play.players.set(players)
    return play


class EmptyPerformerFirstsTests(StatsRequests, APITestCase):
    def test_no_plays_give_no_firsts_of_any_performer_kind(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                with self.assertNumQueries(2):
                    result = self.get("firsts", kind=kind)
                self.assertEqual(
                    result,
                    {
                        "filters": {"scope": "all", "kind": kind},
                        "total_plays": 0,
                        "labels": [],
                        "values": [],
                        "items": [],
                    },
                )


class PerformerFirstsTests(StatsRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create(name="지기", major="음악학과", year_id="20")
        cls.other = User.objects.create(name="다른 지기", major="수학과", year_id="22")
        cls.mentee = User.objects.create(
            name="견습 지기", major="물리학과", year_id="24"
        )
        other_mentee = User.objects.create(
            name="다른 견습", major="화학과", year_id="24"
        )

        cls.old_conductor = Conductor.objects.create(name="옛지휘자")
        cls.new_conductor = Conductor.objects.create(name="새지휘자")
        cls.old_orchestra = Orchestra.objects.create(name="옛오케스트라")
        cls.new_orchestra = Orchestra.objects.create(name="새오케스트라")
        # Created in another order than first played, so that no player's id
        # is the id of a play on the player's first date.
        # No instrument: labelled by the bare name, as in stats/soloists.
        cls.singer = Player.objects.create(name="가수", instrument="")
        cls.violinist = Player.objects.create(
            name="바이올리니스트", instrument="바이올린"
        )
        cls.cellist = Player.objects.create(name="첼리스트", instrument="첼로")

        old = {"conductor": cls.old_conductor, "orchestra": cls.old_orchestra}
        new = {"conductor": cls.new_conductor, "orchestra": cls.new_orchestra}
        # Fall 2024: the old performers' first play.
        add_play(
            datetime.date(2024, 9, 10),
            users=[cls.member],
            players=[cls.cellist],
            **old,
        )
        # Spring 2025. Another member plays the new performers first, on 3/5.
        add_play(
            datetime.date(2025, 3, 5),
            users=[cls.other],
            players=[cls.violinist],
            **new,
        )
        # Two members and two mentees: each play is on more than one row with
        # include_mentees. The singer's first play, with the violinist.
        add_play(
            datetime.date(2025, 3, 12),
            users=[cls.member, cls.other],
            mentees=[cls.mentee, other_mentee],
            players=[cls.violinist, cls.singer],
            **new,
        )
        # The old performers again, inside the range: not a first.
        add_play(
            datetime.date(2025, 3, 12),
            time=2,
            users=[cls.member],
            players=[cls.cellist],
            **old,
        )
        # No conductor, orchestra or players.
        add_play(datetime.date(2025, 3, 20), users=[cls.member])

        def semester(year, num):
            return Semester.objects.create(
                year=year, semester_num=num, start_time="09:30", end_time="17:40"
            )

        cls.fall_2024 = semester(2024, 2)
        cls.spring_2025 = semester(2025, 1)

    def item(self, performer, count, first_played, name=None):
        return {
            "id": performer.id,
            "name": name or performer.name,
            "count": count,
            "first_played": first_played,
        }

    def expected_new(self, kind):
        """The spring 2025 firsts, with all their plays counted."""
        if kind == "player":
            return [
                self.item(self.violinist, 2, "2025-03-05", "바이올리니스트 (바이올린)"),
                self.item(self.singer, 1, "2025-03-12", "가수"),
            ]
        if kind == "conductor":
            return [self.item(self.new_conductor, 2, "2025-03-05")]
        return [self.item(self.new_orchestra, 2, "2025-03-05")]

    def test_firsts_list_performers_first_played_in_the_range(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind, start="2025-03-01")
                self.assertEqual(
                    result["filters"],
                    {"scope": "all", "start": "2025-03-01", "kind": kind},
                )
                self.assertEqual(result["total_plays"], 4)
                items = self.expected_new(kind)
                self.assertEqual(result["items"], items)
                self.assertEqual(result["labels"], [i["name"] for i in items])
                self.assertEqual(result["values"], [i["count"] for i in items])
                # The same for the semester.
                result = self.get("firsts", kind=kind, semester_id=self.spring_2025.id)
                self.assertEqual(result["items"], items)

    def test_firsts_without_a_range_list_every_performer(self):
        result = self.get("firsts", kind="player")
        self.assertEqual(
            result["items"],
            [
                self.item(self.cellist, 2, "2024-09-10", "첼리스트 (첼로)"),
                *self.expected_new("player"),
            ],
        )
        for kind, old, new in (
            ("conductor", self.old_conductor, self.new_conductor),
            ("orchestra", self.old_orchestra, self.new_orchestra),
        ):
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind)
                self.assertEqual(
                    result["items"],
                    [
                        self.item(old, 2, "2024-09-10"),
                        self.item(new, 2, "2025-03-05"),
                    ],
                )

    def test_firsts_leave_out_performers_first_played_before_the_range(self):
        # The old performers were first played in fall 2024.
        for kind in KINDS:
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind, semester_id=self.fall_2024.id)
                self.assertEqual(len(result["items"]), 1)
                self.assertEqual(result["items"][0]["first_played"], "2024-09-10")
                result = self.get("firsts", kind=kind, start="2025-03-12")
                names = [item["name"] for item in result["items"]]
                self.assertEqual(names, ["가수"] if kind == "player" else [])

    def test_firsts_count_only_the_filtered_plays(self):
        params = {"start": "2025-03-01", "end": "2025-03-10"}
        for kind in KINDS:
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind, **params)
                self.assertEqual(result["total_plays"], 1)
                # The 3/5 play only: the singer has no play in the range.
                first, *_ = self.expected_new(kind)
                self.assertEqual(result["items"], [{**first, "count": 1}])

    def test_firsts_date_both_players_of_one_play_by_each_ones_first_play(self):
        # The 3/12 play has both; the violinist was first played on 3/5.
        result = self.get("firsts", kind="player", start="2025-03-12", end="2025-03-12")
        self.assertEqual(
            result["items"], [self.item(self.singer, 1, "2025-03-12", "가수")]
        )
        result = self.get("firsts", kind="player", start="2025-03-05")
        self.assertEqual(
            [(i["id"], i["first_played"]) for i in result["items"]],
            [(self.violinist.id, "2025-03-05"), (self.singer.id, "2025-03-12")],
        )

    def test_firsts_date_a_first_play_from_all_plays_not_another_members(self):
        # The member's first play of the new performers is 3/12; the club's is
        # the other member's on 3/5.
        params = {"user_id": self.member.id, "start": "2025-03-01"}
        for kind in KINDS:
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind, **params)
                self.assertEqual(result["total_plays"], 3)
                self.assertEqual(
                    result["items"],
                    [{**item, "count": 1} for item in self.expected_new(kind)],
                )

    def test_firsts_count_a_play_once_with_mentee_sessions(self):
        params = {"user_id": self.mentee.id, "include_mentees": "true"}
        for kind in KINDS:
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind, **params)
                self.assertEqual(result["total_plays"], 1)
                self.assertEqual(
                    result["items"],
                    [{**item, "count": 1} for item in self.expected_new(kind)],
                )

    def test_firsts_leave_out_plays_without_a_performer(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                result = self.get("firsts", kind=kind, start="2025-03-20")
                self.assertEqual(result["total_plays"], 1)
                self.assertEqual(result["items"], [])
                self.assertEqual(result["labels"], [])

    def test_firsts_of_one_day_are_ordered_by_name_then_id(self):
        # One April day per kind, after every other play.
        for day, kind, model in (
            (datetime.date(2025, 4, 1), "conductor", Conductor),
            (datetime.date(2025, 4, 2), "orchestra", Orchestra),
        ):
            with self.subTest(kind=kind):
                # Created and played out of name order.
                last = model.objects.create(name="하")
                first = model.objects.create(name="가")
                twin = model.objects.create(name="가")
                for time, performer in enumerate((twin, last, first), start=1):
                    add_play(day, time=time, **{kind: performer})
                result = self.get("firsts", kind=kind, start="2025-04-01")
                self.assertEqual(
                    [(i["id"], i["name"]) for i in result["items"]],
                    [(first.id, "가"), (twin.id, "가"), (last.id, "하")],
                )

        players = [
            Player.objects.create(name="하연주자", instrument="첼로"),
            Player.objects.create(name="가연주자", instrument="피아노"),
            Player.objects.create(name="가연주자", instrument="첼로"),
            Player.objects.create(name="가연주자", instrument="첼로"),
            Player.objects.create(name="가연주자", instrument=""),
        ]
        day = datetime.date(2025, 4, 3)
        add_play(day, players=players[:3])
        add_play(day, time=2, players=players[3:])
        result = self.get("firsts", kind="player", start="2025-04-03")
        self.assertEqual(
            [(i["id"], i["name"]) for i in result["items"]],
            [
                (players[4].id, "가연주자"),
                (players[2].id, "가연주자 (첼로)"),
                (players[3].id, "가연주자 (첼로)"),
                (players[1].id, "가연주자 (피아노)"),
                (players[0].id, "하연주자 (첼로)"),
            ],
        )
        self.assertEqual(result["total_plays"], 2)

    def test_firsts_kind_must_name_a_known_kind(self):
        for kind in ("players", "soloist", "Conductor", "orchestras"):
            with self.subTest(kind=kind):
                error = self.get_error("firsts", kind=kind)
                self.assertEqual(list(error), ["kind"])
                self.assertTrue(error["kind"])

    def test_firsts_of_performers_take_three_queries(self):
        # The count, the filtered groups, and the first dates of all plays.
        scopes = [
            {},
            {"start": "2025-03-01"},
            {"user_id": self.mentee.id, "include_mentees": "true"},
        ]
        for kind in KINDS:
            for params in scopes:
                with self.subTest(kind=kind, params=params):
                    with self.assertNumQueries(3):
                        self.get("firsts", kind=kind, **params)
            with self.subTest(kind=kind, params="semester_id"):
                # The semester's months take one more.
                with self.assertNumQueries(4):
                    self.get("firsts", kind=kind, semester_id=self.spring_2025.id)
            with self.subTest(kind=kind, params="no group"):
                # No group in the filter: the first dates are not read.
                with self.assertNumQueries(2):
                    self.get("firsts", kind=kind, start="2026-01-01")
