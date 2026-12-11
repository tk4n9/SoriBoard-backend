"""?weekday= and ?slot= on the shared stats filter: every stats card and plays/
narrowed to the plays of one 요일 (0=월 … 6=일) and/or one 타임 number, the ids
of stats/weekdays and stats/slots."""

import datetime

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.time_manage.models import (
    Composer,
    Music,
    Semester,
    TimeInfo,
    TimeMusic,
    User,
)
from apps.time_manage.tests.test_stats import ENDPOINTS, StatsRequests

AXES = ["weekdays", "slots"]
ALL = ENDPOINTS + AXES + ["plays"]

MONDAY = datetime.date(2024, 3, 4)
WEDNESDAY = datetime.date(2024, 3, 6)
SUNDAY = datetime.date(2024, 3, 10)
OLD_MONDAY = datetime.date(2023, 10, 2)  # 2023 2학기; the rest are 2024 1학기.

# (date, 타임, who: "a" is 가지기 alone, "b" 나지기 alone, "all" both 지기 and
# both 견습, then the plays as (composer, requested)).
SESSIONS = [
    (MONDAY, 1, "a", [("바흐", True), ("모차르트", False)]),
    (MONDAY, 2, "all", [("바흐", False), ("브람스", True)]),
    (WEDNESDAY, 2, "b", [("모차르트", False)]),
    (WEDNESDAY, 3, "b", [("브람스", False)]),
    (SUNDAY, 3, "a", [("바흐", False)]),
    (OLD_MONDAY, 2, "b", [("브람스", False)]),
]
BIRTH_YEARS = {"바흐": 1685, "모차르트": 1756, "브람스": 1833}


class ScheduleFilterRequests(StatsRequests):
    def plays(self, **params):
        response = self.client.get(reverse("plays"), {"limit": 100, **params})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def total(self, name, **params):
        if name == "plays":
            return self.plays(**params)["count"]
        return self.get(name, **params)["total_plays"]

    def assert_empty_axes(self, **params):
        for name in AXES:
            with self.subTest(endpoint=name, **params):
                result = self.get(name, **params)
                self.assertEqual(result["total_plays"], 0)
                self.assertEqual(result["labels"], [])
                self.assertEqual(result["values"], [])
                self.assertEqual(result["items"], [])
        page = self.plays(**params)
        self.assertEqual(page["count"], 0)
        self.assertEqual(page["results"], [])


class EmptyScheduleFilterTests(ScheduleFilterRequests, APITestCase):
    def test_no_plays_give_zero_counts_and_empty_charts(self):
        for params in ({"weekday": 0}, {"slot": 1}, {"weekday": 6, "slot": 2}):
            with self.subTest(**params):
                self.assert_no_plays(**params)
                self.assert_empty_axes(**params)
                filters = self.get("summary", **params)["filters"]
                self.assertEqual(filters, {"scope": "all", **params})


class ScheduleFilterTests(ScheduleFilterRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name):
            return User.objects.create(name=name, major="음악학과", year_id="20")

        cls.gigi_a, cls.gigi_b = user("가지기"), user("나지기")
        cls.mentee_c, mentee_d = user("다견습"), user("라견습")
        cls.fall_2023 = Semester.objects.create(
            year=2023, semester_num=2, start_time="09:30", end_time="17:40"
        )
        cls.spring_2024 = Semester.objects.create(
            year=2024, semester_num=1, start_time="09:30", end_time="17:40"
        )
        cls.composers, works = {}, {}
        for name, birth_year in BIRTH_YEARS.items():
            composer = Composer.objects.create(name=name, birth_year=birth_year)
            cls.composers[name] = composer.id
            works[name] = Music.objects.create(composer=composer, title=f"{name}의 곡")

        # (date, 타임) -> play ids
        cls.play_ids = {}
        for date, time, who, plays in SESSIONS:
            info = TimeInfo.objects.create(date=date, time=time, arrival_time="09:30")
            if who == "a":
                info.users.set([cls.gigi_a])
            elif who == "b":
                info.users.set([cls.gigi_b])
            else:
                info.users.set([cls.gigi_a, cls.gigi_b])
                info.mentees.set([cls.mentee_c, mentee_d])
            cls.play_ids[(date, time)] = [
                TimeMusic.objects.create(
                    time=info, music=works[name], order=order, is_requested=requested
                ).id
                for order, (name, requested) in enumerate(plays, start=1)
            ]

    def ids(self, *sessions):
        return [i for session in sessions for i in self.play_ids[session]]

    def listed(self, **params):
        return [row["id"] for row in self.plays(**params)["results"]]

    def test_every_endpoint_counts_the_plays_of_each_weekday_and_slot_item(self):
        for param, axis in (("weekday", "weekdays"), ("slot", "slots")):
            items = self.get(axis)["items"]
            self.assertEqual(
                sum(item["count"] for item in items), len(self.ids(*self.play_ids))
            )
            for item in items:
                for name in ALL:
                    with self.subTest(param=param, id=item["id"], endpoint=name):
                        params = {param: item["id"]}
                        self.assertEqual(self.total(name, **params), item["count"])
                        if name != "plays":
                            filters = self.get(name, **params)["filters"]
                            self.assertIs(type(filters[param]), int)
                            self.assertEqual(filters[param], item["id"])

    def test_weekday_ids_are_monday_zero_to_sunday_six(self):
        self.assertEqual(
            [(i["id"], i["name"]) for i in self.get("weekdays")["items"]],
            [(0, "월"), (2, "수"), (6, "일")],
        )
        # Sunday is 6 (ISO), not 0 or 1 as in Django's week_day.
        self.assertEqual(self.listed(weekday=6), self.ids((SUNDAY, 3)))
        self.assertCountEqual(
            self.listed(weekday=0),
            self.ids((MONDAY, 1), (MONDAY, 2), (OLD_MONDAY, 2)),
        )
        self.assertCountEqual(
            self.listed(weekday=2), self.ids((WEDNESDAY, 2), (WEDNESDAY, 3))
        )
        for empty in (1, 3, 4, 5):
            with self.subTest(weekday=empty):
                self.assertEqual(self.listed(weekday=empty), [])

    def test_slot_is_the_number_of_the_session(self):
        self.assertCountEqual(self.listed(slot=1), self.ids((MONDAY, 1)))
        self.assertCountEqual(
            self.listed(slot=2),
            self.ids((MONDAY, 2), (WEDNESDAY, 2), (OLD_MONDAY, 2)),
        )
        # Every play of 3타임 is first in its session: the slot is not the order.
        self.assertCountEqual(
            self.listed(slot=3), self.ids((WEDNESDAY, 3), (SUNDAY, 3))
        )

    def test_weekday_and_slot_combine(self):
        self.assertCountEqual(
            self.listed(weekday=0, slot=2), self.ids((MONDAY, 2), (OLD_MONDAY, 2))
        )
        self.assertEqual(self.listed(weekday=6, slot=1), [])
        weekdays = self.get("weekdays", slot=2)
        self.assertEqual(weekdays["filters"], {"scope": "all", "slot": 2})
        self.assertEqual(weekdays["labels"], ["월", "수"])
        self.assertEqual(weekdays["values"], [3, 1])
        slots = self.get("slots", weekday=0)
        self.assertEqual(slots["filters"], {"scope": "all", "weekday": 0})
        self.assertEqual(slots["labels"], ["1타임", "2타임"])
        self.assertEqual(slots["values"], [2, 3])
        summary = self.get("summary", weekday=0, slot=2)
        self.assertEqual(summary["filters"], {"scope": "all", "weekday": 0, "slot": 2})
        self.assertEqual(summary["total_plays"], 3)
        self.assertEqual(summary["sessions"], 2)

    def test_with_mentees_each_play_counts_once(self):
        # 2024-03-04 2타임 has two 지기 and two 견습: four rows per play.
        cases = [
            (self.mentee_c, {"weekday": 0}, 2),
            (self.mentee_c, {"slot": 2}, 2),
            (self.mentee_c, {"weekday": 0, "slot": 2}, 2),
            (self.mentee_c, {"weekday": 2}, 0),
            (self.gigi_a, {"weekday": 0}, 4),
            (self.gigi_a, {"slot": 2}, 2),
            (self.gigi_a, {"weekday": 6, "slot": 3}, 1),
        ]
        for user, params, expected in cases:
            scope = {"user_id": user.id, "include_mentees": "true", **params}
            for name in ALL:
                with self.subTest(user=user.name, endpoint=name, **params):
                    self.assertEqual(self.total(name, **scope), expected)
            listed = self.listed(**scope)
            self.assertEqual(len(listed), len(set(listed)))
            self.assertEqual(len(listed), expected)

    def test_weekday_and_slot_and_the_other_filters_combine(self):
        bach, brahms = self.composers["바흐"], self.composers["브람스"]
        cases = [
            ({"semester_id": self.spring_2024.id, "weekday": 0}, 4),
            ({"semester_id": self.fall_2023.id, "weekday": 0}, 1),
            ({"semester_id": self.fall_2023.id, "slot": 1}, 0),
            ({"semester_id": self.spring_2024.id, "slot": 2}, 3),
            ({"composer_id": brahms, "weekday": 0}, 2),
            ({"composer_id": brahms, "slot": 3}, 1),
            ({"composer_id": bach, "weekday": 6, "slot": 3}, 1),
            ({"composer_id": bach, "weekday": 2}, 0),
            ({"era": "바로크", "weekday": 6}, 1),
            ({"era": "고전", "slot": 2}, 1),
            ({"era": "낭만", "weekday": 0, "slot": 2}, 2),
            ({"start": "2024-03-05", "weekday": 0}, 0),
            ({"end": "2024-03-06", "slot": 2}, 4),
        ]
        for params, expected in cases:
            for name in ALL:
                with self.subTest(endpoint=name, **params):
                    self.assertEqual(self.total(name, **params), expected)
        filters = self.get(
            "summary", semester_id=self.spring_2024.id, composer_id=brahms, weekday=0
        )["filters"]
        self.assertEqual(
            filters,
            {
                "scope": "all",
                "semester_id": str(self.spring_2024.id),
                "start": "2024-03-01",
                "end": "2024-08-31",
                "composer_id": brahms,
                "weekday": 0,
            },
        )

    def test_on_plays_q_and_requested_combine_too(self):
        cases = [
            ({"q": "브람스", "weekday": 0}, self.ids((MONDAY, 2), (OLD_MONDAY, 2))[1:]),
            ({"q": "바흐", "slot": 1}, self.ids((MONDAY, 1))[:1]),
            (
                {"requested": "true", "weekday": 0},
                [self.ids((MONDAY, 1))[0], self.ids((MONDAY, 2))[1]],
            ),
            ({"requested": "true", "slot": 3}, []),
            ({"requested": "false", "weekday": 6}, self.ids((SUNDAY, 3))),
        ]
        for params, expected in cases:
            with self.subTest(**params):
                self.assertCountEqual(self.listed(**params), expected)

    def test_a_weekday_or_slot_with_no_plays_gives_the_empty_answer(self):
        for params in (
            {"weekday": 1},
            {"slot": 9},
            {"slot": 2**63 - 1},
            {"weekday": 6, "slot": 1},
            {"semester_id": self.fall_2023.id, "weekday": 2},
        ):
            with self.subTest(**params):
                self.assert_no_plays(**params)
                self.assert_empty_axes(**params)

    def test_blank_weekday_and_slot_are_no_filter(self):
        for name in ENDPOINTS + AXES:
            with self.subTest(endpoint=name):
                blank = self.get(name, weekday="", slot="")
                self.assertEqual(blank, self.get(name))
                self.assertNotIn("weekday", blank["filters"])
                self.assertNotIn("slot", blank["filters"])
        self.assertEqual(self.plays(weekday="", slot=""), self.plays())
        self.assertEqual(self.get("summary", weekday="")["filters"], {"scope": "all"})

    def test_a_malformed_weekday_or_slot_is_a_400_naming_it(self):
        cases = [
            ("weekday", "7"),
            ("weekday", "-1"),
            ("weekday", "월"),
            ("weekday", "1.5"),
            ("slot", "x"),
            ("slot", str(2**63)),
        ]
        for param, value in cases:
            for name in ENDPOINTS + AXES:
                with self.subTest(endpoint=name, **{param: value}):
                    error = self.get_error(name, **{param: value})
                    self.assertEqual(list(error), [param])
                    self.assertTrue(error[param])
            with self.subTest(endpoint="plays", **{param: value}):
                response = self.client.get(reverse("plays"), {param: value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.json()), [param])

    def test_weekday_and_slot_add_no_queries(self):
        user = {"user_id": self.mentee_c.id, "include_mentees": "true"}
        for scope in ({}, user, {"semester_id": self.spring_2024.id}):
            for name in ALL:
                with self.subTest(endpoint=name, scope=scope):
                    with CaptureQueriesContext(connection) as without:
                        self.total(name, **scope)
                    with CaptureQueriesContext(connection) as with_both:
                        self.total(name, weekday=0, slot=2, **scope)
                    self.assertEqual(len(with_both), len(without))
