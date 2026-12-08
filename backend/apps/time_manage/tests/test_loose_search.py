"""?loose=true on plays/ (선곡 기록) and composers/ (작곡가 정리): a name also
matches when it differs only by case, spaces, dots, dashes or NFKC form, as in
catalog/duplicates/."""

import datetime
import unicodedata

from django.urls import reverse
from rest_framework.test import APITestCase

from apps.time_manage.models import (
    Composer,
    Conductor,
    Music,
    MusicDetail,
    Orchestra,
    Player,
    TimeInfo,
    TimeMusic,
    User,
)

EMPTY_PAGE = {"count": 0, "next": None, "previous": None, "results": []}


class LoosePlaysRequests:
    def get(self, **params):
        response = self.client.get(reverse("plays"), params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def ids(self, **params):
        return sorted(row["id"] for row in self.get(**params)["results"])


def make_session(date, time=1):
    return TimeInfo.objects.create(date=date, time=time, arrival_time="09:30:00")


class EmptyLoosePlaysTests(LoosePlaysRequests, APITestCase):
    def test_no_plays_give_an_empty_page(self):
        self.assertEqual(self.get(q="JS Bach", loose="true"), EMPTY_PAGE)

    def test_an_empty_catalog_reads_each_table_once(self):
        # The count, plus composers, musics, players, conductors and orchestras.
        with self.assertNumQueries(6):
            self.assertEqual(self.get(q="JS Bach", loose="true"), EMPTY_PAGE)


class LoosePlaysTests(LoosePlaysRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.info = make_session(datetime.date(2024, 3, 4))
        cls.order = 0

        def play(music, **fields):
            cls.order += 1
            return TimeMusic.objects.create(
                time=cls.info, order=cls.order, source="CD", music=music, **fields
            )

        cls.dotted = Composer.objects.create(name="J.S. Bach")
        cls.spaced = Composer.objects.create(name="J. S. Bach")
        cls.other = Composer.objects.create(name="가상 작곡가")
        cls.dotted_play = play(
            Music.objects.create(composer=cls.dotted, title="소품 1")
        )
        cls.spaced_play = play(
            Music.objects.create(composer=cls.spaced, title="소품 2")
        )

        cls.op67 = play(Music.objects.create(composer=cls.other, title="교향곡 Op.67"))
        cls.op_67 = play(
            Music.objects.create(composer=cls.other, title="교향곡 Op. 67")
        )

        cls.plain = Music.objects.create(composer=cls.other, title="무명 소품")
        cls.dashed_player = Player.objects.create(name="김-가상", instrument="첼로")
        cls.spaced_player = Player.objects.create(name="김 가상", instrument="비올라")
        cls.dashed_player_play = play(cls.plain)
        cls.dashed_player_play.players.set([cls.dashed_player])
        cls.both_players_play = play(cls.plain)
        cls.both_players_play.players.set([cls.dashed_player, cls.spaced_player])

        cls.conductor = Conductor.objects.create(name="Karl-Heinz Muster")
        cls.conductor_play = play(cls.plain, conductor=cls.conductor)
        cls.orchestra = Orchestra.objects.create(name="Musterstadt Phil.")
        cls.orchestra_play = play(cls.plain, orchestra=cls.orchestra)

        cls.unrelated = play(cls.plain)

    def test_a_composer_is_found_by_every_spelling(self):
        bach = sorted([self.dotted_play.id, self.spaced_play.id])
        for q in ("JS Bach", "J.S. Bach", "J. S. Bach", "jsbach", "J-S-Bach"):
            with self.subTest(q=q):
                self.assertEqual(self.ids(q=q, loose="true"), bach)

    def test_without_loose_the_answer_is_letter_for_letter(self):
        for params in ({}, {"loose": "false"}, {"loose": ""}):
            with self.subTest(params=params):
                self.assertEqual(self.ids(q="JS Bach", **params), [])
                self.assertEqual(
                    self.ids(q="J.S. Bach", **params), [self.dotted_play.id]
                )

    def test_a_title_is_found_by_every_spelling(self):
        both = sorted([self.op67.id, self.op_67.id])
        self.assertEqual(self.ids(q="op67", loose="true"), both)
        self.assertEqual(self.ids(q="Op.67", loose="true"), both)
        self.assertEqual(self.ids(q="Op.67"), [self.op67.id])

    def test_a_player_conductor_and_orchestra_are_found_by_every_spelling(self):
        players = sorted([self.dashed_player_play.id, self.both_players_play.id])
        self.assertEqual(self.ids(q="김가상", loose="true"), players)
        self.assertEqual(self.ids(q="김가상"), [])
        self.assertEqual(
            self.ids(q="karl heinz", loose="true"), [self.conductor_play.id]
        )
        self.assertEqual(self.ids(q="karl heinz"), [])
        self.assertEqual(
            self.ids(q="musterstadtphil", loose="true"), [self.orchestra_play.id]
        )
        self.assertEqual(self.ids(q="musterstadtphil"), [])

    def test_a_play_matching_twice_is_listed_once(self):
        # Two matching players; and composer plus title ("교향곡" under 가상).
        result = self.get(q="김 가상", loose="true")
        self.assertEqual(result["count"], 2)
        self.assertEqual(
            sorted(row["id"] for row in result["results"]),
            sorted([self.dashed_player_play.id, self.both_players_play.id]),
        )
        # 교향곡 Op.67 matches by its title and by its composer's name.
        Composer.objects.filter(id=self.other.id).update(name="교향곡 작곡가")
        result = self.get(q="교 향 곡", loose="true", limit=100)
        ids = [row["id"] for row in result["results"]]
        others = TimeMusic.objects.filter(music__composer=self.other)
        self.assertEqual(sorted(ids), sorted(others.values_list("id", flat=True)))
        self.assertEqual(result["count"], len(ids))
        self.assertIn(self.op67.id, ids)

    def test_full_width_and_decomposed_names_are_found_as_typed(self):
        wide = Composer.objects.create(name="Ｂｕｘｔｅｈｕｄｅ")
        decomposed = Composer.objects.create(
            name=unicodedata.normalize("NFD", "가상 북스테후데")
        )
        wide_play = TimeMusic.objects.create(
            time=self.info,
            order=100,
            source="CD",
            music=Music.objects.create(composer=wide, title="소품 3"),
        )
        decomposed_play = TimeMusic.objects.create(
            time=self.info,
            order=101,
            source="CD",
            music=Music.objects.create(composer=decomposed, title="소품 4"),
        )
        self.assertEqual(self.ids(q="buxtehude", loose="true"), [wide_play.id])
        self.assertEqual(self.ids(q="buxtehude"), [])
        self.assertEqual(self.ids(q="북스테후데", loose="true"), [decomposed_play.id])
        self.assertEqual(self.ids(q="북스테후데"), [])

    def test_loose_keeps_every_plain_match(self):
        # Instrument and 세부 제목 still match as typed.
        detail = MusicDetail.objects.create(music=self.plain, semi_title="가상 부제")
        TimeMusic.objects.filter(id=self.unrelated.id).update(music_detail=detail)
        self.assertEqual(self.ids(q="첼로", loose="true"), self.ids(q="첼로"))
        self.assertEqual(self.ids(q="가상 부제", loose="true"), [self.unrelated.id])
        everyone = self.ids(limit=100)
        self.assertEqual(
            self.ids(q="가상", loose="true", limit=100), self.ids(q="가상", limit=100)
        )
        self.assertEqual(self.ids(loose="true", limit=100), everyone)
        self.assertEqual(self.ids(q="  ", loose="true", limit=100), everyone)

    def test_a_q_of_only_punctuation_adds_nothing(self):
        for q in (" . - ", "·", "--"):
            with self.subTest(q=q):
                self.assertEqual(self.ids(q=q, loose="true"), self.ids(q=q))

    def test_loose_combines_with_the_stats_filter_and_requested(self):
        TimeMusic.objects.filter(id=self.spaced_play.id).update(is_requested=True)
        self.assertEqual(
            self.ids(q="JS Bach", loose="true", requested="true"),
            [self.spaced_play.id],
        )
        self.assertEqual(
            self.ids(q="JS Bach", loose="true", requested="false"),
            [self.dotted_play.id],
        )
        self.assertEqual(
            self.ids(q="JS Bach", loose="true", composer_id=self.dotted.id),
            [self.dotted_play.id],
        )
        self.assertEqual(self.ids(q="JS Bach", loose="true", start="2024-03-05"), [])

    def test_the_next_page_keeps_loose(self):
        first = self.get(q="JS Bach", loose="true", limit=1)
        self.assertEqual(first["count"], 2)
        self.assertIn("loose=true", first["next"])
        second = self.client.get(first["next"]).json()
        self.assertEqual(
            sorted([first["results"][0]["id"], second["results"][0]["id"]]),
            sorted([self.dotted_play.id, self.spaced_play.id]),
        )

    def test_a_malformed_loose_is_a_400_naming_it(self):
        for value in ("maybe", "2"):
            with self.subTest(value=value):
                response = self.client.get(
                    reverse("plays"), {"q": "JS Bach", "loose": value}
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("loose", response.json())


class LoosePlaysQueryCountTests(LoosePlaysRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        member = User.objects.create(name="지기", major="음악학과", year_id="20")
        mentee = User.objects.create(name="견습 지기", major="물리학과", year_id="24")
        cls.info = make_session(datetime.date(2024, 3, 4))
        cls.info.users.set([member])
        cls.info.mentees.set([mentee])
        cls.players = [
            Player.objects.create(name=f"연주자 {n}", instrument="피아노")
            for n in range(2)
        ]
        cls.order = 0

    def add_plays(self, composer_name, count):
        composer = Composer.objects.create(name=composer_name)
        music = Music.objects.create(composer=composer, title=f"{composer_name} 소품")
        for _ in range(count):
            self.order += 1
            play = TimeMusic.objects.create(
                time=self.info, order=self.order, source="CD", music=music
            )
            play.players.set(self.players)

    def test_loose_adds_five_table_reads_whatever_the_page_size(self):
        # Today's page with q takes 5 queries: count, page, players, 지기, 견습 지기.
        self.add_plays("J.S. Bach", 1)
        with self.assertNumQueries(5):
            self.assertEqual(self.get(q="J.S. Bach")["count"], 1)
        with self.assertNumQueries(10):
            self.assertEqual(self.get(q="JS Bach", loose="true")["count"], 1)
        self.add_plays("J. S. Bach", 29)
        with self.assertNumQueries(10):
            result = self.get(q="JS Bach", loose="true", limit=100)
        self.assertEqual(result["count"], 30)
        self.assertEqual(len(result["results"][-1]["player_ids"]), 2)

    def test_a_q_of_only_punctuation_reads_no_table(self):
        self.add_plays("J.S. Bach", 1)
        with self.assertNumQueries(1):
            self.assertEqual(self.get(q=" . - ", loose="true"), EMPTY_PAGE)


class LooseComposersTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        info = make_session(datetime.date(2024, 3, 4))
        cls.order = 0

        def composer(name, plays):
            made = Composer.objects.create(name=name)
            music = Music.objects.create(composer=made, title=f"{name} 소품")
            for _ in range(plays):
                cls.order += 1
                TimeMusic.objects.create(
                    time=info, order=cls.order, source="CD", music=music
                )
            return made

        cls.dashed = composer("림스키-코르사코프", 1)
        cls.spaced = composer("림스키 코르사코프", 3)
        cls.plain = composer("림스키코르사코프 2세", 2)
        cls.other = composer("가상 작곡가", 5)

    def names(self, **params):
        response = self.client.get(reverse("composerlist-list"), params)
        self.assertEqual(response.status_code, 200, response.content)
        return [composer["name"] for composer in response.json()]

    def test_every_spelling_is_listed_most_played_first(self):
        self.assertEqual(self.names(q="림스키코르사코프"), [self.plain.name])
        self.assertEqual(
            self.names(q="림스키코르사코프", loose="true"),
            [self.spaced.name, self.plain.name, self.dashed.name],
        )
        self.assertEqual(self.names(q="Rimsky", loose="true"), self.names(q="Rimsky"))

    def test_limit_keeps_the_most_played(self):
        self.assertEqual(
            self.names(q="림스키-코르사코프", loose="true", limit=2),
            [self.spaced.name, self.plain.name],
        )

    def test_without_loose_the_answer_is_letter_for_letter(self):
        for params in ({}, {"loose": "false"}, {"loose": ""}):
            with self.subTest(params=params):
                self.assertEqual(
                    self.names(q="림스키-코르사코프", **params), [self.dashed.name]
                )

    def test_a_q_of_only_punctuation_or_none_adds_nothing(self):
        everyone = self.names()
        self.assertEqual(self.names(loose="true"), everyone)
        self.assertEqual(self.names(q=" - ", loose="true"), self.names(q=" - "))
        self.assertEqual(self.names(q=" . ", loose="true"), [])

    def test_a_malformed_loose_is_a_400_naming_it(self):
        response = self.client.get(
            reverse("composerlist-list"), {"q": "림스키", "loose": "maybe"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("loose", response.json())

    def test_loose_takes_two_queries(self):
        with self.assertNumQueries(2):
            self.assertEqual(len(self.names(q="림스키코르사코프", loose="true")), 3)
        with self.assertNumQueries(2):
            self.names(q="작곡가", loose="true")


class EmptyLooseComposersTests(APITestCase):
    def test_no_composers_give_an_empty_list(self):
        response = self.client.get(
            reverse("composerlist-list"), {"q": "림스키", "loose": "true"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
