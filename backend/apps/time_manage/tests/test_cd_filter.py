"""?cd_id= on plays/ (선곡 기록): the plays of one 음반, matched exactly but for
case and the spaces around either side, so a 음반 번호 can link to its plays."""

import datetime
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse
from rest_framework.test import APITestCase

from apps.time_manage.models import (
    Composer,
    Music,
    Player,
    TimeInfo,
    TimeMusic,
    User,
)

EMPTY_PAGE = {"count": 0, "next": None, "previous": None, "results": []}


class CdPlaysRequests:
    def get(self, **params):
        response = self.client.get(reverse("plays"), params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def ids(self, **params):
        return sorted(row["id"] for row in self.get(**params)["results"])


def make_session(date, time=1, users=(), mentees=()):
    info = TimeInfo.objects.create(date=date, time=time, arrival_time="09:30:00")
    info.users.set(users)
    info.mentees.set(mentees)
    return info


class EmptyCdPlaysTests(CdPlaysRequests, APITestCase):
    def test_no_plays_give_an_empty_page(self):
        self.assertEqual(self.get(cd_id="DG-4471"), EMPTY_PAGE)


class CdPlaysTests(CdPlaysRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.jigi = [
            User.objects.create(name=f"지기 {n}", major="음악학과", year_id="20")
            for n in range(2)
        ]
        cls.mentees = [
            User.objects.create(name=f"견습 {n}", major="물리학과", year_id="24")
            for n in range(2)
        ]
        # Two 지기 and two 견습 on the early session: one play, several join rows.
        cls.early = make_session(
            datetime.date(2024, 3, 4), users=cls.jigi, mentees=cls.mentees
        )
        cls.late = make_session(datetime.date(2024, 5, 6))
        cls.order = 0
        composer = Composer.objects.create(name="가상 작곡가 (음반)")
        cls.sonata = Music.objects.create(composer=composer, title="소나타 1번")
        cls.symphony = Music.objects.create(composer=composer, title="교향곡 2번")

        def play(cd_id, info=None, music=None, **fields):
            cls.order += 1
            return TimeMusic.objects.create(
                time=info or cls.early,
                order=cls.order,
                source="CD",
                cd_id=cd_id,
                music=music or cls.sonata,
                **fields,
            )

        cls.typed = play("DG-4471")
        cls.padded = play(" DG-4471 ", info=cls.late, music=cls.symphony)
        cls.lower = play("dg-4471", info=cls.late, is_requested=True)
        cls.digits = play("4471")
        cls.other = play("DG-1234")
        cls.null = play(None)
        cls.blank = play("")
        cls.dg_4471 = sorted([cls.typed.id, cls.padded.id, cls.lower.id])
        cls.every_play = sorted(
            p.id
            for p in (
                cls.typed,
                cls.padded,
                cls.lower,
                cls.digits,
                cls.other,
                cls.null,
                cls.blank,
            )
        )

    def test_every_spelling_of_one_cd_matches_whatever_its_case_and_spaces(self):
        for value in ("DG-4471", " dg-4471 ", "dg-4471", "Dg-4471"):
            with self.subTest(cd_id=value):
                result = self.get(cd_id=value)
                self.assertEqual(result["count"], 3)
                self.assertEqual(
                    sorted(row["id"] for row in result["results"]), self.dg_4471
                )

    def test_the_match_is_exact_not_contains(self):
        self.assertEqual(self.ids(cd_id="4471"), [self.digits.id])
        self.assertEqual(self.ids(cd_id="DG-1234"), [self.other.id])
        for value in ("DG-447", "DG-9999", "DG", "471"):
            with self.subTest(cd_id=value):
                self.assertEqual(self.get(cd_id=value), EMPTY_PAGE)

    def test_percent_and_underscore_are_not_wildcards(self):
        for value in ("DG_4471", "DG%", "%", "_", "DG-447_"):
            with self.subTest(cd_id=value):
                self.assertEqual(self.get(cd_id=value)["count"], 0)

    def test_blank_or_spaces_only_cd_id_is_no_filter(self):
        everything = self.get()
        self.assertEqual(everything["count"], 7)
        for value in ("", "   "):
            with self.subTest(cd_id=repr(value)):
                self.assertEqual(self.get(cd_id=value), everything)
        self.assertEqual(self.ids(cd_id=""), self.every_play)

    def test_null_and_blank_cd_ids_never_match(self):
        listed = set()
        for value in ("DG-4471", "4471", "DG-1234", "null", "None"):
            listed.update(self.ids(cd_id=value))
        self.assertNotIn(self.null.id, listed)
        self.assertNotIn(self.blank.id, listed)

    def test_cd_id_ands_with_q(self):
        self.assertEqual(self.ids(cd_id="dg-4471", q="교향곡"), [self.padded.id])
        self.assertEqual(
            self.ids(cd_id="dg-4471", q="소나타"), [self.typed.id, self.lower.id]
        )
        self.assertEqual(self.ids(cd_id="4471", q="교향곡"), [])
        self.assertEqual(
            self.ids(cd_id="DG-4471", q="교향 2", words="true", loose="true"),
            [self.padded.id],
        )

    def test_cd_id_ands_with_start_and_end(self):
        self.assertEqual(
            self.ids(cd_id="DG-4471", start="2024-05-06"),
            [self.padded.id, self.lower.id],
        )
        self.assertEqual(self.ids(cd_id="DG-4471", end="2024-03-04"), [self.typed.id])
        self.assertEqual(self.ids(cd_id="4471", start="2024-05-01"), [])

    def test_cd_id_ands_with_requested(self):
        self.assertEqual(self.ids(cd_id="DG-4471", requested="true"), [self.lower.id])
        self.assertEqual(
            self.ids(cd_id="DG-4471", requested="false"),
            [self.typed.id, self.padded.id],
        )

    def test_cd_id_ands_with_include_mentees_and_lists_a_play_once(self):
        for user in self.jigi + self.mentees:
            with self.subTest(user=user.name):
                result = self.get(
                    cd_id="DG-4471", user_id=user.id, include_mentees="true"
                )
                self.assertEqual(result["count"], 1)
                self.assertEqual(
                    [row["id"] for row in result["results"]], [self.typed.id]
                )
        self.assertEqual(self.ids(cd_id="DG-4471", user_id=self.mentees[0].id), [])
        self.assertEqual(
            self.ids(cd_id="DG-4471", user_id=self.jigi[1].id), [self.typed.id]
        )

    def test_cd_id_keeps_order_oldest_and_the_page_links(self):
        newest = self.get(cd_id="DG-4471")
        self.assertEqual(
            [row["id"] for row in newest["results"]],
            [self.lower.id, self.padded.id, self.typed.id],
        )
        oldest = self.get(cd_id="DG-4471", order="oldest", limit=2)
        self.assertEqual(
            [row["id"] for row in oldest["results"]], [self.typed.id, self.padded.id]
        )
        self.assertEqual(oldest["count"], 3)
        next_params = parse_qs(urlsplit(oldest["next"]).query)
        self.assertEqual(next_params["cd_id"], ["DG-4471"])
        self.assertEqual(next_params["order"], ["oldest"])
        second = self.client.get(oldest["next"]).json()
        self.assertEqual([row["id"] for row in second["results"]], [self.lower.id])
        self.assertEqual(
            parse_qs(urlsplit(second["previous"]).query)["cd_id"], ["DG-4471"]
        )

    def test_a_value_longer_than_the_column_gets_400_naming_cd_id(self):
        for value in ("D" * 21, "DG-4471-" + "9" * 13, " " + "x" * 21 + " "):
            with self.subTest(cd_id=value):
                response = self.client.get(reverse("plays"), {"cd_id": value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.json()), ["cd_id"])
        # 20 characters, or 21 with the surrounding spaces, is a valid answer.
        self.assertEqual(self.get(cd_id="D" * 20), EMPTY_PAGE)
        self.assertEqual(self.ids(cd_id=" DG-4471" + " " * 14), self.dg_4471)

    def test_a_page_with_cd_id_takes_five_queries_as_one_without(self):
        players = [
            Player.objects.create(name=f"연주자 {n}", instrument="피아노")
            for n in range(2)
        ]
        for play in TimeMusic.objects.all():
            play.players.set(players)
        with self.assertNumQueries(5):
            self.get()
        with self.assertNumQueries(5):
            result = self.get(cd_id="DG-4471")
        self.assertEqual(len(result["results"]), 3)
        self.assertEqual(len(result["results"][0]["player_ids"]), 2)
        with self.assertNumQueries(5):
            self.get(cd_id="DG-4471", q="가상", order="oldest")
