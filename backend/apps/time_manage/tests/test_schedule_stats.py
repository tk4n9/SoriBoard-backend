"""stats/weekdays/ and stats/slots/: plays by the 요일 and the 타임 of their session."""

import datetime

from rest_framework.test import APITestCase

from apps.time_manage.models import (
    Composer,
    Music,
    Player,
    Semester,
    TimeInfo,
    TimeMusic,
    User,
)
from apps.time_manage.tests.test_stats import StatsRequests

AXES = ("weekdays", "slots")


def item(id, name, count, sessions):
    return {"id": id, "name": name, "count": count, "sessions": sessions}


class EmptyScheduleStatsTests(StatsRequests, APITestCase):
    def test_no_plays_give_zero_and_empty_lists(self):
        for name in AXES:
            with self.subTest(endpoint=name):
                result = self.get(name)
                self.assertEqual(result["filters"], {"scope": "all"})
                self.assertEqual(result["total_plays"], 0)
                self.assertEqual(result["labels"], [])
                self.assertEqual(result["values"], [])
                self.assertEqual(result["items"], [])

    def test_malformed_filters_are_rejected(self):
        for name in AXES:
            for param, value in (("start", "2024-13-01"), ("user_id", "abc")):
                with self.subTest(endpoint=name, param=param):
                    error = self.get_error(name, **{param: value})
                    self.assertEqual(list(error), [param])


class ScheduleStatsTests(StatsRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name):
            return User.objects.create(name=name, major="음악학과", year_id="20")

        cls.gigi_a, cls.gigi_b = user("가지기"), user("나지기")
        mentee_c, mentee_d = user("다견습"), user("라견습")
        cls.spring_2024 = Semester.objects.create(
            year=2024, semester_num=1, start_time="09:30", end_time="17:40"
        )
        cls.player = Player.objects.create(name="마연주", instrument="피아노")

        def work(name, birth_year):
            composer = Composer.objects.create(name=name, birth_year=birth_year)
            return Music.objects.create(composer=composer, title=f"{name}의 곡")

        baroque, classical, romantic = (
            work("바로크작곡가", 1685),
            work("고전작곡가", 1756),
            work("낭만작곡가", 1833),
        )

        def session(date, time, users, mentees=()):
            info = TimeInfo.objects.create(date=date, time=time, arrival_time="09:30")
            info.users.set(users)
            info.mentees.set(mentees)
            return info

        def play(info, music, order=1, requested=False, players=()):
            tm = TimeMusic.objects.create(
                time=info, music=music, order=order, is_requested=requested
            )
            tm.players.set(players)

        # 월 1타임 (2024-1학기)
        monday = session(datetime.date(2024, 3, 4), 1, [cls.gigi_a])
        play(monday, baroque)
        # 수 3타임, two 지기 and two 견습: two plays
        wednesday = session(
            datetime.date(2024, 3, 6),
            3,
            [cls.gigi_a, cls.gigi_b],
            [mentee_c, mentee_d],
        )
        play(wednesday, classical, requested=True, players=[cls.player])
        play(wednesday, romantic, order=2)
        # 다음 주 수 3타임
        next_wednesday = session(datetime.date(2024, 3, 13), 3, [cls.gigi_b])
        play(next_wednesday, romantic, players=[cls.player])
        # 토 1타임
        saturday = session(datetime.date(2024, 3, 9), 1, [cls.gigi_b])
        play(saturday, baroque)
        # 일 4타임
        sunday = session(datetime.date(2024, 3, 10), 4, [cls.gigi_a])
        play(sunday, romantic, requested=True)
        # 월 1타임, 2023-2학기 (outside the 2024-1학기)
        old_monday = session(datetime.date(2023, 10, 2), 1, [cls.gigi_a])
        play(old_monday, classical)

    def test_weekdays_count_plays_and_sessions_monday_first_sunday_last(self):
        result = self.get("weekdays")
        self.assertEqual(result["filters"], {"scope": "all"})
        self.assertEqual(result["total_plays"], 7)
        # 화 목 금 have no plays and are left out; 일 is last (ISO, not Sunday = 1).
        self.assertEqual(result["labels"], ["월", "수", "토", "일"])
        self.assertEqual(result["values"], [2, 3, 1, 1])
        self.assertEqual(
            result["items"],
            [
                item(0, "월", 2, 2),
                item(2, "수", 3, 2),
                item(5, "토", 1, 1),
                item(6, "일", 1, 1),
            ],
        )

    def test_slots_count_plays_and_sessions_in_slot_order(self):
        result = self.get("slots")
        self.assertEqual(result["filters"], {"scope": "all"})
        self.assertEqual(result["total_plays"], 7)
        # 2타임 has no plays and is left out.
        self.assertEqual(result["labels"], ["1타임", "3타임", "4타임"])
        self.assertEqual(result["values"], [3, 3, 1])
        self.assertEqual(
            result["items"],
            [
                item(1, "1타임", 3, 3),
                item(3, "3타임", 3, 2),
                item(4, "4타임", 1, 1),
            ],
        )

    def test_include_mentees_counts_each_play_and_session_once(self):
        # The 수 session has two 지기 and two 견습: the users and mentees joins
        # turn each of its plays into several rows.
        params = {"user_id": self.gigi_a.id, "include_mentees": "true"}
        weekdays = self.get("weekdays", **params)
        self.assertEqual(weekdays["filters"]["include_mentees"], True)
        self.assertEqual(weekdays["total_plays"], 5)
        self.assertEqual(
            weekdays["items"],
            [item(0, "월", 2, 2), item(2, "수", 2, 1), item(6, "일", 1, 1)],
        )
        slots = self.get("slots", **params)
        self.assertEqual(slots["total_plays"], 5)
        self.assertEqual(
            slots["items"],
            [item(1, "1타임", 2, 2), item(3, "3타임", 2, 1), item(4, "4타임", 1, 1)],
        )

    def test_values_add_up_to_the_summary_total_under_each_filter(self):
        cases = [
            {},
            {"semester_id": self.spring_2024.id},
            {"user_id": self.gigi_b.id},
            {"user_id": self.gigi_a.id, "include_mentees": "true"},
            {"player_id": self.player.id},
        ]
        for params in cases:
            summary = self.get("summary", **params)
            for name in AXES:
                with self.subTest(endpoint=name, params=params):
                    result = self.get(name, **params)
                    self.assertEqual(result["filters"], summary["filters"])
                    self.assertEqual(result["total_plays"], summary["total_plays"])
                    self.assertEqual(sum(result["values"]), result["total_plays"])
                    self.assertEqual(
                        [i["count"] for i in result["items"]], result["values"]
                    )
                    # A session has one date and one 타임, so it sits in one key.
                    self.assertEqual(
                        sum(i["sessions"] for i in result["items"]),
                        summary["sessions"],
                    )

    def test_semester_filter_leaves_out_the_older_monday(self):
        result = self.get("weekdays", semester_id=self.spring_2024.id)
        self.assertEqual(result["filters"]["start"], "2024-03-01")
        self.assertEqual(result["items"][0], item(0, "월", 1, 1))

    def test_era_narrows_the_counts(self):
        weekdays = self.get("weekdays", era="고전")
        self.assertEqual(weekdays["filters"], {"scope": "all", "era": "고전"})
        self.assertEqual(weekdays["total_plays"], 2)
        self.assertEqual(weekdays["items"], [item(0, "월", 1, 1), item(2, "수", 1, 1)])
        slots = self.get("slots", era="고전")
        self.assertEqual(
            slots["items"], [item(1, "1타임", 1, 1), item(3, "3타임", 1, 1)]
        )

    def test_requested_narrows_the_counts(self):
        weekdays = self.get("weekdays", requested="true")
        self.assertEqual(weekdays["filters"], {"scope": "all", "requested": True})
        self.assertEqual(weekdays["total_plays"], 2)
        self.assertEqual(weekdays["items"], [item(2, "수", 1, 1), item(6, "일", 1, 1)])
        slots = self.get("slots", requested="false")
        self.assertEqual(slots["filters"], {"scope": "all", "requested": False})
        self.assertEqual(
            slots["items"], [item(1, "1타임", 3, 3), item(3, "3타임", 2, 2)]
        )

    def test_each_endpoint_takes_two_queries(self):
        for name in AXES:
            with self.subTest(endpoint=name):
                # The total and the grouped read.
                with self.assertNumQueries(2):
                    self.get(name)
