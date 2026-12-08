"""?requested= on the shared stats filter: every stats card and plays/ narrowed
to the 신청곡 (true) or to the rest (false)."""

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

# (날짜, 작곡가, 신청곡). 2023-10-02 는 2023 2학기, 나머지는 2024 1학기.
# 2024-03-04 타임에는 지기 둘과 견습 둘, 2024-03-11 타임에는 지기 하나.
PLAYS = [
    (datetime.date(2023, 10, 2), "바흐", False),
    (datetime.date(2023, 10, 2), "바흐", True),
    (datetime.date(2024, 3, 4), "바흐", True),
    (datetime.date(2024, 3, 4), "브람스", False),
    (datetime.date(2024, 3, 11), "브람스", True),
    (datetime.date(2024, 3, 11), "브람스", True),
    (datetime.date(2024, 3, 11), "브람스", True),
]
REQUESTED = {True: 5, False: 2}


class RequestedRequests(StatsRequests):
    def plays(self, **params):
        response = self.client.get(reverse("plays"), {"limit": 100, **params})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def total(self, name, **params):
        if name == "plays":
            return self.plays(**params)["count"]
        return self.get(name, **params)["total_plays"]

    def filters(self, name, **params):
        return self.get(name, **params)["filters"]


class EmptyRequestedFilterTests(RequestedRequests, APITestCase):
    def test_no_plays_give_zero_counts_and_empty_charts(self):
        for value in ("true", "false"):
            with self.subTest(requested=value):
                self.assert_no_plays(requested=value)
                self.assertEqual(self.plays(requested=value)["count"], 0)

    def test_no_plays_need_no_extra_query(self):
        with self.assertNumQueries(1):
            self.plays(requested="true")
        with self.assertNumQueries(1):
            self.get("diversity", requested="true")


class RequestedFilterTests(RequestedRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.members = [
            User.objects.create(name=f"지기{i}", major="음악학과", year_id="20")
            for i in range(2)
        ]
        cls.mentees = [
            User.objects.create(name=f"견습{i}", major="물리학과", year_id="24")
            for i in range(2)
        ]
        cls.fall_2023 = Semester.objects.create(
            year=2023, semester_num=2, start_time="09:30", end_time="17:40"
        )
        cls.spring_2024 = Semester.objects.create(
            year=2024, semester_num=1, start_time="09:30", end_time="17:40"
        )
        cls.composers = {}
        sessions = {}
        cls.play_ids = {True: [], False: []}
        for date, name, requested in PLAYS:
            if name not in cls.composers:
                composer = Composer.objects.create(name=name)
                music = Music.objects.create(composer=composer, title=f"{name}의 곡")
                cls.composers[name] = (composer, music)
            if date not in sessions:
                info = TimeInfo.objects.create(date=date, time=1, arrival_time="09:30")
                if date == datetime.date(2024, 3, 4):
                    info.users.set(cls.members)
                    info.mentees.set(cls.mentees)
                elif date == datetime.date(2024, 3, 11):
                    info.users.set(cls.members[:1])
                sessions[date] = info
            play = TimeMusic.objects.create(
                time=sessions[date],
                music=cls.composers[name][1],
                order=len(cls.play_ids[True]) + len(cls.play_ids[False]) + 1,
                is_requested=requested,
            )
            cls.play_ids[requested].append(play.id)

    def composer_id(self, name):
        return self.composers[name][0].id

    def test_every_endpoint_counts_only_or_no_requests(self):
        for name in ENDPOINTS + ["plays"]:
            with self.subTest(endpoint=name):
                everything = self.total(name)
                self.assertEqual(everything, len(PLAYS))
                for requested, value in ((True, "true"), (False, "false")):
                    self.assertEqual(
                        self.total(name, requested=value), REQUESTED[requested]
                    )
                    if name != "plays":
                        self.assertIs(
                            self.filters(name, requested=value)["requested"],
                            requested,
                        )
                self.assertEqual(
                    self.total(name, requested="true")
                    + self.total(name, requested="false"),
                    everything,
                )

    def test_plays_lists_exactly_the_requests_or_the_rest(self):
        for requested, value in ((True, "true"), (False, "false")):
            with self.subTest(requested=value):
                ids = [row["id"] for row in self.plays(requested=value)["results"]]
                self.assertCountEqual(ids, self.play_ids[requested])

    def test_summary_requested_follows_the_filter(self):
        self.assertEqual(self.get("summary")["requested"], 5)
        only = self.get("summary", requested="true")
        self.assertEqual(only["requested"], only["total_plays"])
        self.assertEqual(only["requested"], 5)
        rest = self.get("summary", requested="false")
        self.assertEqual(rest["requested"], 0)
        self.assertEqual(rest["total_plays"], 2)

    def test_top_composers_rank_only_the_requests(self):
        self.assertEqual(self.counts(self.get("composers")), {"브람스": 4, "바흐": 3})
        result = self.get("composers", requested="true")
        self.assertEqual(result["filters"], {"scope": "all", "requested": True})
        self.assertEqual(result["total_plays"], 5)
        self.assertEqual(result["labels"], ["브람스", "바흐"])
        self.assertEqual(result["values"], [3, 2])
        self.assertEqual(
            [item["id"] for item in result["items"]],
            [self.composer_id("브람스"), self.composer_id("바흐")],
        )
        rest = self.get("composers", requested="false")
        self.assertEqual(rest["labels"], ["바흐", "브람스"])
        self.assertEqual(rest["values"], [1, 1])

    def test_with_mentees_each_play_counts_once(self):
        # 지기0 is in both 2024 타임, 견습0 only in the one with four people.
        expected = {
            self.members[0]: {True: 4, False: 1},
            self.mentees[0]: {True: 1, False: 1},
        }
        for user, counts in expected.items():
            for requested, value in ((True, "true"), (False, "false")):
                params = {
                    "user_id": user.id,
                    "include_mentees": "true",
                    "requested": value,
                }
                with self.subTest(user=user.name, requested=value):
                    for name in ENDPOINTS + ["plays"]:
                        self.assertEqual(self.total(name, **params), counts[requested])
                    summary = self.get("summary", **params)
                    self.assertEqual(
                        summary["requested"], counts[requested] if requested else 0
                    )
                    filters = summary["filters"]
                    self.assertEqual(filters["requested"], requested)
                    self.assertEqual(filters["user_id"], user.id)

    def test_requested_and_the_other_filters_combine(self):
        bach, brahms = self.composer_id("바흐"), self.composer_id("브람스")
        cases = [
            ({"composer_id": bach, "requested": "true"}, 2),
            ({"composer_id": bach, "requested": "false"}, 1),
            ({"composer_id": brahms, "requested": "true"}, 3),
            ({"composer_id": brahms, "requested": "false"}, 1),
            ({"semester_id": self.fall_2023.id, "requested": "true"}, 1),
            ({"semester_id": self.fall_2023.id, "requested": "false"}, 1),
            ({"semester_id": self.spring_2024.id, "requested": "true"}, 4),
            (
                {
                    "composer_id": bach,
                    "semester_id": self.spring_2024.id,
                    "requested": "false",
                },
                0,
            ),
            (
                {
                    "composer_id": brahms,
                    "semester_id": self.spring_2024.id,
                    "requested": "false",
                },
                1,
            ),
            ({"start": "2024-03-05", "requested": "true"}, 3),
        ]
        for params, expected in cases:
            for name in ("summary", "composers", "plays"):
                with self.subTest(endpoint=name, **params):
                    self.assertEqual(self.total(name, **params), expected)
        filters = self.filters(
            "summary",
            composer_id=bach,
            semester_id=self.fall_2023.id,
            requested="false",
        )
        self.assertEqual(
            filters,
            {
                "scope": "all",
                "semester_id": str(self.fall_2023.id),
                "start": "2023-09-01",
                "end": "2024-02-29",
                "composer_id": bach,
                "requested": False,
            },
        )

    def test_firsts_date_first_plays_over_every_play(self):
        # 바흐 was first played (not as a request) on 2023-10-02, before start;
        # its request on 2024-03-04 does not make it a first. 브람스 was first
        # played on 2024-03-04, though not as a request: it is a first, with
        # its three requests counted.
        result = self.get("firsts", start="2024-03-01", requested="true")
        self.assertEqual(result["total_plays"], 4)
        self.assertEqual(
            result["items"],
            [
                {
                    "id": self.composer_id("브람스"),
                    "name": "브람스",
                    "count": 3,
                    "first_played": "2024-03-04",
                }
            ],
        )
        self.assertEqual(
            result["filters"],
            {
                "scope": "all",
                "start": "2024-03-01",
                "requested": True,
                "kind": "composer",
            },
        )
        # Without a range both are firsts, each with its own count.
        items = self.get("firsts", requested="false", kind="work")["items"]
        self.assertEqual(
            [(item["name"], item["count"], item["first_played"]) for item in items],
            [
                ("바흐 - 바흐의 곡", 1, "2023-10-02"),
                ("브람스 - 브람스의 곡", 1, "2024-03-04"),
            ],
        )

    def test_blank_requested_is_no_filter(self):
        for name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(self.get(name, requested=""), self.get(name))
                self.assertNotIn("requested", self.filters(name, requested=""))
                self.assertNotIn("requested", self.filters(name))
        self.assertEqual(self.plays(requested=""), self.plays())
        self.assertEqual(self.filters("summary"), {"scope": "all"})
        self.assertEqual(self.get("summary")["total_plays"], len(PLAYS))

    def test_a_malformed_requested_is_a_400_naming_requested(self):
        for value in ("maybe", "2", "truee"):
            for name in ENDPOINTS:
                with self.subTest(endpoint=name, requested=value):
                    error = self.get_error(name, requested=value)
                    self.assertEqual(list(error), ["requested"])
                    self.assertTrue(error["requested"])
            with self.subTest(endpoint="plays", requested=value):
                response = self.client.get(reverse("plays"), {"requested": value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.json()), ["requested"])

    def test_requested_adds_no_queries(self):
        user = {"user_id": self.mentees[0].id, "include_mentees": "true"}
        for scope in ({}, user, {"semester_id": self.spring_2024.id}):
            for name in ENDPOINTS + ["plays"]:
                for value in ("true", "false"):
                    with self.subTest(endpoint=name, scope=scope, requested=value):
                        with CaptureQueriesContext(connection) as without:
                            self.total(name, **scope)
                        with CaptureQueriesContext(connection) as with_requested:
                            self.total(name, requested=value, **scope)
                        self.assertEqual(len(with_requested), len(without))
