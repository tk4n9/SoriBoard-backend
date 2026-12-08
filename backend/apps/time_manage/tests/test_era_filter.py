"""?era= on the shared stats filter: every stats card and plays/ narrowed to one 시대."""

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

ERAS = ["중세", "바로크", "고전", "낭만", "근현대", "미상"]

# (작곡가, 출생년도, 시대 보정, 차트에서의 시대). None 작곡가는 곡 없는 선곡.
CASES = [
    ("경계1599", 1599, None, "중세"),
    ("경계1600", 1600, None, "바로크"),
    ("경계1709", 1709, None, "바로크"),
    ("경계1710", 1710, None, "고전"),
    ("경계1769", 1769, None, "고전"),
    ("경계1770", 1770, None, "낭만"),
    ("경계1879", 1879, None, "낭만"),
    ("경계1880", 1880, None, "근현대"),
    ("보정바로크", 1900, "바로크", "바로크"),  # 보정이 출생년도를 이긴다
    ("빈보정", 1650, "", "바로크"),  # 빈 보정은 없는 것
    ("이십세기", 1820, "20세기", "낭만"),  # 라벨이 아닌 보정은 출생년도로
    ("보정미상", 1750, "미상", "미상"),
    ("연도없음", None, None, "미상"),
    (None, None, None, "미상"),
]
TOTALS = {"중세": 1, "바로크": 4, "고전": 2, "낭만": 3, "근현대": 1, "미상": 3}


class EraRequests(StatsRequests):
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


class EmptyEraFilterTests(EraRequests, APITestCase):
    def test_no_plays_give_zero_counts_and_empty_charts(self):
        self.assert_no_plays(era="낭만")
        self.assertEqual(self.plays(era="낭만")["count"], 0)

    def test_no_plays_need_no_extra_query(self):
        with self.assertNumQueries(1):
            self.plays(era="낭만")
        with self.assertNumQueries(1):
            self.get("diversity", era="낭만")


class EraFilterTests(EraRequests, APITestCase):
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
        cls.composers = {}
        cls.plays_by_era = {era: [] for era in ERAS}
        cls.dates = {}
        for i, (name, birth_year, override, era) in enumerate(CASES):
            music = None
            if name is not None:
                composer = Composer.objects.create(
                    name=name, birth_year=birth_year, era_override=override
                )
                cls.composers[name] = composer
                music = Music.objects.create(composer=composer, title=f"{name}의 곡")
            # Even rows in 2023 2학기, odd rows in 2024 1학기.
            if i % 2 == 0:
                date = datetime.date(2023, 10, 2) + datetime.timedelta(days=i)
            else:
                date = datetime.date(2024, 3, 4) + datetime.timedelta(days=i)
            info = TimeInfo.objects.create(date=date, time=1, arrival_time="09:30")
            info.users.set(cls.members)
            info.mentees.set(cls.mentees)
            play = TimeMusic.objects.create(time=info, music=music, order=1)
            cls.plays_by_era[era].append(play.id)
            cls.dates[play.id] = date

    def test_the_eras_chart_puts_each_composer_in_its_era(self):
        eras = self.get("eras")
        self.assertEqual(eras["total_plays"], len(CASES))
        self.assertEqual(self.counts(eras), TOTALS)

    def test_each_boundary_composer_falls_in_its_era(self):
        # The bounds themselves, not only "filtered = chart": both sides share
        # ERA_BUCKETS, so a moved bound would pass that check alone.
        for name, _, _, era in CASES:
            if name is None:
                continue
            with self.subTest(composer=name):
                ranked = self.get("composers", era=era, limit=100)
                self.assertIn(name, ranked["labels"])
                composer_id = self.composers[name].id
                for other in ERAS:
                    total = self.total("summary", era=other, composer_id=composer_id)
                    self.assertEqual(total, int(other == era), other)

    def test_every_endpoint_counts_the_plays_of_one_era(self):
        chart = self.counts(self.get("eras"))
        for era in ERAS:
            expected = chart.get(era, 0)
            self.assertEqual(expected, TOTALS[era])
            for name in ENDPOINTS + ["plays"]:
                with self.subTest(era=era, endpoint=name):
                    self.assertEqual(self.total(name, era=era), expected)
                    if name != "plays":
                        self.assertEqual(self.filters(name, era=era)["era"], era)

    def test_plays_lists_exactly_the_plays_of_one_era(self):
        for era in ERAS:
            with self.subTest(era=era):
                ids = [row["id"] for row in self.plays(era=era)["results"]]
                self.assertCountEqual(ids, self.plays_by_era[era])

    def test_eras_chart_narrowed_to_one_era_lists_only_it(self):
        result = self.get("eras", era="바로크")
        self.assertEqual(result["labels"], ["바로크"])
        self.assertEqual(result["values"], [4])
        self.assertEqual(
            result["items"], [{"id": "바로크", "name": "바로크", "count": 4}]
        )
        self.assertEqual(result["unknown_share"], 0)

    def test_top_composers_narrowed_to_one_era_rank_only_its_composers(self):
        result = self.get("composers", era="고전")
        self.assertEqual(result["labels"], ["경계1710", "경계1769"])
        self.assertEqual(result["values"], [1, 1])

    def test_with_mentees_each_play_counts_and_lists_once(self):
        for user in self.members + self.mentees:
            for era in ERAS:
                params = {"user_id": user.id, "include_mentees": "true", "era": era}
                with self.subTest(user=user.name, era=era):
                    for name in ENDPOINTS:
                        self.assertEqual(self.total(name, **params), TOTALS[era])
                    ids = [row["id"] for row in self.plays(**params)["results"]]
                    self.assertCountEqual(ids, self.plays_by_era[era])

    def test_era_and_the_other_filters_combine(self):
        override = self.composers["보정바로크"].id
        self.assertEqual(self.total("summary", composer_id=override, era="바로크"), 1)
        # Born 1900, but its override says 바로크.
        self.assertEqual(self.total("summary", composer_id=override, era="근현대"), 0)
        self.assertEqual(self.total("plays", composer_id=override, era="근현대"), 0)

        def in_range(era, start, end):
            return sum(
                start <= self.dates[play] <= end for play in self.plays_by_era[era]
            )

        fall = (datetime.date(2023, 9, 1), datetime.date(2024, 2, 29))
        spring = (datetime.date(2024, 3, 4), datetime.date(2024, 3, 12))
        for era in ERAS:
            with self.subTest(era=era):
                for name in ("summary", "plays"):
                    self.assertEqual(
                        self.total(name, era=era, semester_id=self.fall_2023.id),
                        in_range(era, *fall),
                    )
                    self.assertEqual(
                        self.total(
                            name,
                            era=era,
                            start=str(spring[0]),
                            end=str(spring[1]),
                        ),
                        in_range(era, *spring),
                    )
        filters = self.filters("summary", era="낭만", semester_id=self.fall_2023.id)
        self.assertEqual(filters["era"], "낭만")
        self.assertEqual(filters["semester_id"], str(self.fall_2023.id))

    def test_blank_era_is_no_filter(self):
        for name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(self.get(name, era=""), self.get(name))
                self.assertNotIn("era", self.filters(name, era=""))
        self.assertEqual(self.plays(era=""), self.plays())
        self.assertEqual(self.filters("summary"), {"scope": "all"})

    def test_an_unknown_era_is_a_400_naming_era(self):
        for value in ("바로크시대", "baroque", " 바로크", "20세기"):
            for name in ENDPOINTS:
                with self.subTest(endpoint=name, era=value):
                    error = self.get_error(name, era=value)
                    self.assertEqual(list(error), ["era"])
                    self.assertTrue(error["era"])
            with self.subTest(endpoint="plays", era=value):
                response = self.client.get(reverse("plays"), {"era": value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.json()), ["era"])

    def test_era_adds_no_queries(self):
        user = {"user_id": self.mentees[0].id, "include_mentees": "true"}
        for scope in ({}, user, {"semester_id": self.fall_2023.id}):
            for name in ENDPOINTS + ["plays"]:
                with self.subTest(endpoint=name, scope=scope):
                    with CaptureQueriesContext(connection) as without:
                        self.total(name, **scope)
                    with CaptureQueriesContext(connection) as with_era:
                        self.total(name, era="바로크", **scope)
                    self.assertEqual(len(with_era), len(without))
