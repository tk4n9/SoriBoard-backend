"""?words=true on plays/ (선곡 기록): q is split on whitespace and a play is kept
when every word matches one of its fields (composer, title, 세부 제목, a player's
name or instrument, conductor or orchestra), so '바흐 마태' finds the piece."""

import datetime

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
from apps.time_manage.views import play_loose_ids

EMPTY_PAGE = {"count": 0, "next": None, "previous": None, "results": []}


class WordPlaysRequests:
    def get(self, **params):
        response = self.client.get(reverse("plays"), params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def ids(self, **params):
        return sorted(row["id"] for row in self.get(**params)["results"])


def make_session(date, time=1):
    return TimeInfo.objects.create(date=date, time=time, arrival_time="09:30:00")


class EmptyWordPlaysTests(WordPlaysRequests, APITestCase):
    def test_no_plays_give_an_empty_page_in_one_query(self):
        with self.assertNumQueries(1):
            self.assertEqual(self.get(q="바흐 마태", words="true"), EMPTY_PAGE)


class WordPlaysTests(WordPlaysRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.info = make_session(datetime.date(2024, 3, 4))
        cls.late_info = make_session(datetime.date(2024, 5, 6))
        cls.order = 0

        def play(music, info=None, **fields):
            cls.order += 1
            return TimeMusic.objects.create(
                time=info or cls.info,
                order=cls.order,
                source="CD",
                music=music,
                **fields,
            )

        cls.bach = Composer.objects.create(name="바흐 (가상)")
        cls.matthew = Music.objects.create(composer=cls.bach, title="마태 수난곡")
        cls.matthew_play = play(cls.matthew)
        cls.matthew_late = play(cls.matthew, info=cls.late_info, is_requested=True)
        cls.fugue_play = play(Music.objects.create(composer=cls.bach, title="푸가 1번"))

        cls.writer = Composer.objects.create(name="가상 작곡가 A")
        # Both words of '마태 수난곡' are in its title, but not as one phrase.
        cls.reordered_play = play(
            Music.objects.create(composer=cls.writer, title="수난곡 편곡: 마태")
        )
        cls.symphony = Music.objects.create(composer=cls.writer, title="교향곡 1번")
        cls.karajan = Conductor.objects.create(name="카라얀 (가상)")
        cls.symphony_karajan = play(cls.symphony, conductor=cls.karajan)
        cls.symphony_plain = play(cls.symphony)

        cls.orchestra = Orchestra.objects.create(name="모의 필하모닉")
        cls.violinist = Player.objects.create(name="김연주", instrument="바이올린")
        cls.cellist = Player.objects.create(name="이연주", instrument="첼로")
        cls.duo_play = play(
            Music.objects.create(composer=cls.writer, title="소나타 2번"),
            orchestra=cls.orchestra,
        )
        cls.duo_play.players.set([cls.violinist, cls.cellist])

        detail = MusicDetail.objects.create(music=cls.symphony, semi_title="2악장")
        cls.movement_play = play(cls.symphony, music_detail=detail)

    def test_two_words_in_two_fields_find_the_play_only_with_words(self):
        for q, expected in (
            (
                "바흐 마태",
                [self.matthew_play.id, self.matthew_late.id],
            ),  # composer, title
            ("교향곡 카라얀", [self.symphony_karajan.id]),  # title, conductor
            ("김연주 모의", [self.duo_play.id]),  # player, orchestra
            ("첼로 소나타", [self.duo_play.id]),  # instrument, title
            ("2악장 교향곡", [self.movement_play.id]),  # 세부 제목, title
        ):
            with self.subTest(q=q):
                self.assertEqual(self.ids(q=q, words="true"), sorted(expected))
                self.assertEqual(self.ids(q=q), [])
                self.assertEqual(self.ids(q=q, words="false"), [])

    def test_every_word_must_match(self):
        self.assertEqual(self.ids(q="바흐 마태 없는말", words="true"), [])
        self.assertEqual(self.ids(q="바흐 카라얀", words="true"), [])
        self.assertEqual(self.ids(q="없는말", words="true"), [])

    def test_one_word_gives_todays_answer(self):
        everyone = self.ids(limit=100)
        for q in ("바흐", "교향곡", "연주", "첼로", "  카라얀 ", "2악장", "없는말"):
            with self.subTest(q=q):
                self.assertEqual(
                    self.ids(q=q, words="true", limit=100), self.ids(q=q, limit=100)
                )
        self.assertNotEqual(self.ids(q="교향곡", words="true", limit=100), everyone)

    def test_a_phrase_finds_the_same_plays_or_more(self):
        for q in ("마태 수난곡", "가상 작곡가 A", "교향곡 1번", "모의 필하모닉"):
            with self.subTest(q=q):
                phrase = self.ids(q=q, limit=100)
                self.assertTrue(phrase)
                self.assertLessEqual(
                    set(phrase), set(self.ids(q=q, words="true", limit=100))
                )
        self.assertEqual(
            self.ids(q="마태 수난곡", words="true"),
            sorted(
                [self.matthew_play.id, self.matthew_late.id, self.reordered_play.id]
            ),
        )
        self.assertNotIn(self.reordered_play.id, self.ids(q="마태 수난곡"))

    def test_extra_spaces_tabs_and_repeated_words_count_once(self):
        expected = self.ids(q="바흐 마태", words="true")
        for q in ("바흐  마태", "  마태\t바흐 ", "바흐  바흐 마태", "마태\n바흐 마태"):
            with self.subTest(q=q):
                self.assertEqual(self.ids(q=q, words="true"), expected)

    def test_a_blank_q_lists_everything(self):
        everyone = self.ids(limit=100)
        self.assertEqual(len(everyone), 8)
        for q in ("", "  ", "\t"):
            with self.subTest(q=q):
                self.assertEqual(self.ids(q=q, words="true", limit=100), everyone)
        self.assertEqual(self.ids(words="true", limit=100), everyone)

    def test_a_play_matched_through_two_players_is_listed_once(self):
        result = self.get(q="김연주 이연주", words="true")
        self.assertEqual(result["count"], 1)
        self.assertEqual([row["id"] for row in result["results"]], [self.duo_play.id])
        result = self.get(q="연주 바이올린 첼로", words="true")
        self.assertEqual(result["count"], 1)

    def test_words_combine_with_the_stats_filter_and_requested(self):
        self.assertEqual(
            self.ids(q="바흐 마태", words="true", requested="true"),
            [self.matthew_late.id],
        )
        self.assertEqual(
            self.ids(q="바흐 마태", words="true", requested="false"),
            [self.matthew_play.id],
        )
        self.assertEqual(
            self.ids(q="바흐 마태", words="true", start="2024-04-01"),
            [self.matthew_late.id],
        )
        self.assertEqual(
            self.ids(q="수난곡 마태", words="true", composer_id=self.writer.id),
            [self.reordered_play.id],
        )
        self.assertEqual(
            self.ids(q="교향곡 카라얀", words="true", conductor_id=self.karajan.id),
            [self.symphony_karajan.id],
        )

    def test_the_next_page_keeps_words(self):
        first = self.get(q="바흐 마태", words="true", limit=1)
        self.assertEqual(first["count"], 2)
        self.assertIsNone(first["previous"])
        self.assertIn("words=true", first["next"])
        # Newest first: the May play, then the March one.
        self.assertEqual(first["results"][0]["id"], self.matthew_late.id)
        second = self.client.get(first["next"]).json()
        self.assertEqual(second["count"], 2)
        self.assertEqual(
            [row["id"] for row in second["results"]], [self.matthew_play.id]
        )
        self.assertIsNone(second["next"])

    def test_the_items_are_the_usual_play_items(self):
        with_words = self.get(q="카라얀", words="true")
        self.assertEqual(with_words, self.get(q="카라얀"))
        self.assertEqual(with_words["results"][0]["conductor_id"], self.karajan.id)

    def test_a_blank_words_reads_as_false(self):
        self.assertEqual(self.ids(q="바흐 마태", words=""), [])
        self.assertEqual(self.ids(q="바흐", words=""), self.ids(q="바흐"))

    def test_a_malformed_words_is_a_400_naming_it(self):
        for value in ("maybe", "2", "yes please"):
            with self.subTest(value=value):
                response = self.client.get(
                    reverse("plays"), {"q": "바흐 마태", "words": value}
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("words", response.json())

    def test_more_than_ten_distinct_words_is_a_400_naming_q(self):
        eleven = " ".join(f"단어{n}" for n in range(11))
        response = self.client.get(reverse("plays"), {"q": eleven, "words": "true"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"q": ["검색어는 10개 단어까지"]})

    def test_ten_distinct_words_are_allowed(self):
        # Twelve words, four of them distinct.
        twelve = " ".join(["바흐", "마태", "수난곡", "(가상)"] * 3)
        self.assertEqual(
            self.ids(q=twelve, words="true"),
            [self.matthew_play.id, self.matthew_late.id],
        )
        ten = " ".join(f"단어{n}" for n in range(10))
        self.assertEqual(self.get(q=ten, words="true"), EMPTY_PAGE)
        # Eleven words, ten of them distinct.
        self.assertEqual(self.get(q=ten + " 단어0", words="true"), EMPTY_PAGE)

    def test_the_cap_holds_only_with_words(self):
        eleven = " ".join(f"단어{n}" for n in range(11))
        self.assertEqual(self.get(q=eleven), EMPTY_PAGE)
        self.assertEqual(self.get(q=eleven, words="false"), EMPTY_PAGE)


class WordLoosePlaysTests(WordPlaysRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        info = make_session(datetime.date(2024, 3, 4))
        cls.order = 0

        def play(music):
            cls.order += 1
            return TimeMusic.objects.create(
                time=info, order=cls.order, source="CD", music=music
            )

        spaced = Composer.objects.create(name="J. S. Bach")
        cls.spaced_play = play(
            Music.objects.create(composer=spaced, title="마태 수난곡")
        )
        cls.spaced_other = play(Music.objects.create(composer=spaced, title="푸가"))
        dotted = Composer.objects.create(name="J.S.Bach")
        cls.dotted_play = play(
            Music.objects.create(composer=dotted, title="마태 수난곡")
        )
        cls.plain_play = play(
            Music.objects.create(
                composer=Composer.objects.create(name="가상 작곡가"), title="마태 소품"
            )
        )

    def test_each_word_is_matched_loosely(self):
        self.assertEqual(
            self.ids(q="JS Bach 마태", words="true", loose="true"),
            sorted([self.spaced_play.id, self.dotted_play.id]),
        )
        # Neither alone finds it: words without loose, or loose on the whole q.
        self.assertEqual(self.ids(q="JS Bach 마태", words="true"), [])
        self.assertEqual(self.ids(q="JS Bach 마태", loose="true"), [])

    def test_words_and_loose_find_what_loose_finds_and_more(self):
        for q in ("JS Bach", "J S Bach", "jsbach"):
            with self.subTest(q=q):
                loose = self.ids(q=q, loose="true")
                self.assertTrue(loose)
                self.assertLessEqual(
                    set(loose), set(self.ids(q=q, words="true", loose="true"))
                )

    def test_a_word_of_only_punctuation_matches_by_its_plain_text(self):
        # "." is in "J. S. Bach" and "J.S.Bach" as typed; it adds no loose match.
        expected = sorted([self.spaced_play.id, self.dotted_play.id])
        self.assertEqual(self.ids(q=". 마태", words="true"), expected)
        self.assertEqual(self.ids(q=". 마태", words="true", loose="true"), expected)
        self.assertEqual(self.ids(q="- 마태", words="true", loose="true"), [])


class WordPlaysQueryCountTests(WordPlaysRequests, APITestCase):
    @classmethod
    def setUpTestData(cls):
        member = User.objects.create(name="지기", major="음악학과", year_id="20")
        mentee = User.objects.create(name="견습 지기", major="물리학과", year_id="24")
        info = make_session(datetime.date(2024, 3, 4))
        info.users.set([member])
        info.mentees.set([mentee])
        players = [
            Player.objects.create(name=f"연주자 {n}", instrument="피아노")
            for n in range(2)
        ]
        composer = Composer.objects.create(name="가상 작곡가 B")
        music = Music.objects.create(composer=composer, title="교향곡 3번 가단조")
        conductor = Conductor.objects.create(name="가상 지휘자")
        for order in range(30):
            play = TimeMusic.objects.create(
                time=info, order=order, source="CD", music=music, conductor=conductor
            )
            play.players.set(players)

    def test_words_add_where_clauses_not_queries(self):
        # Today's page with q takes 5 queries: count, page, players, 지기, 견습 지기.
        with self.assertNumQueries(5):
            self.assertEqual(self.get(q="교향곡", limit=100)["count"], 30)
        with self.assertNumQueries(5):
            self.assertEqual(self.get(q="교향곡", words="true", limit=100)["count"], 30)
        with self.assertNumQueries(5):
            result = self.get(
                q="교향곡 가상 지휘자 연주자 피아노", words="true", limit=100
            )
        self.assertEqual(result["count"], 30)
        self.assertEqual(len(result["results"][-1]["player_ids"]), 2)

    def test_with_loose_the_five_name_tables_are_read_once(self):
        with self.assertNumQueries(5 + 5):
            result = self.get(q="교향곡 가상지휘자", words="true", loose="true")
        self.assertEqual(result["count"], 30)

    def test_ten_loose_words_still_read_each_name_table_once(self):
        ten = "교향곡 가상지휘자 연주자 피아노 가상 3번 가단조 작곡가B 지휘자 연주자0"
        self.assertEqual(len(ten.split()), 10)
        with self.assertNumQueries(5 + 5):
            result = self.get(q=ten, words="true", loose="true")
        self.assertEqual(result["count"], 30)


class WordLooseReadOnceTests(WordPlaysRequests, APITestCase):
    """With words and loose the name tables are read once per request; each word
    still finds what its own one-word loose search finds."""

    @classmethod
    def setUpTestData(cls):
        info = make_session(datetime.date(2024, 3, 4))
        cls.order = 0

        def play(composer, title, **fields):
            cls.order += 1
            return TimeMusic.objects.create(
                time=info,
                order=cls.order,
                source="CD",
                music=Music.objects.create(composer=composer, title=title),
                **fields,
            )

        cls.spaced_play = play(
            Composer.objects.create(name="J. S. Bach"), "마태 수난곡"
        )
        cls.dotted_play = play(
            Composer.objects.create(name="J.S.Bach"),
            "푸가 BWV 578",
            conductor=Conductor.objects.create(name="H. von Karajan"),
        )
        cls.dashed_play = play(Composer.objects.create(name="바흐-가상"), "소품")
        cls.dashed_play.players.set(
            [Player.objects.create(name="Von Karajan", instrument="피아노")]
        )
        cls.plain_play = play(
            Composer.objects.create(name="가상 작곡가"),
            "마태 소품",
            orchestra=Orchestra.objects.create(name="von-karajan 필하모닉"),
        )
        cls.korsakov_play = play(
            Composer.objects.create(name="Rimsky-Korsakov"), "세헤라자데"
        )

    def test_the_words_find_what_their_one_word_loose_searches_share(self):
        for q in (
            "JS Bach 마태",  # a word that matches only loosely
            "vonkarajan",  # one word in three tables: conductor, player, orchestra
            "vonkarajan jsbach",
            "소품 von-karajan",
            "jsbach jsbach 마태",  # a repeated word
            "바흐 -",  # a word of only punctuation next to a real one
            "- jsbach",
            ". 마태",
            "rimskykorsakov 세헤라자데",
            "jsbach 없는말",
        ):
            with self.subTest(q=q):
                shared = set(self.ids(limit=100))
                for word in q.split():
                    shared &= set(self.ids(q=word, loose="true", limit=100))
                self.assertEqual(
                    self.ids(q=q, words="true", loose="true", limit=100),
                    sorted(shared),
                )
        self.assertEqual(
            self.ids(q="vonkarajan", words="true", loose="true"),
            sorted([self.dotted_play.id, self.dashed_play.id, self.plain_play.id]),
        )
        self.assertEqual(
            self.ids(q="vonkarajan jsbach", words="true", loose="true"),
            [self.dotted_play.id],
        )

    def test_a_word_of_only_punctuation_next_to_a_word_matches_as_typed(self):
        # "-" adds no loose ids and reads no table; "바흐" still reads the five.
        with self.assertNumQueries(5 + 5):
            result = self.get(q="바흐 -", words="true", loose="true")
        self.assertEqual(result["count"], 1)
        self.assertEqual(
            [row["id"] for row in result["results"]], [self.dashed_play.id]
        )
        # As typed, "-" is in the orchestra "von-karajan 필하모닉" of '마태 소품'.
        self.assertEqual(
            self.ids(q="- 마태", words="true", loose="true"), [self.plain_play.id]
        )

    def test_every_word_of_only_punctuation_reads_no_table(self):
        with self.assertNumQueries(1):
            self.assertEqual(self.get(q=". -", words="true", loose="true"), EMPTY_PAGE)

    def test_the_plain_page_is_the_same_with_or_without_words(self):
        for q in ("JS Bach", "vonkarajan", "바흐"):
            with self.subTest(q=q):
                self.assertEqual(
                    self.get(q=q, words="true", loose="true"),
                    self.get(q=q, loose="true"),
                )

    def test_each_word_gets_its_own_ids_and_none_it_holds_as_typed(self):
        with self.assertNumQueries(5):
            found = play_loose_ids(["S. Bach", "vonkarajan", "-", "a"])
        spaced = self.spaced_play.music.composer_id
        dotted = self.dotted_play.music.composer_id
        # "J. S. Bach" holds "S. Bach" as typed: icontains finds it, not the ids.
        self.assertEqual(found["S. Bach"][Composer], [dotted])
        self.assertNotIn(spaced, found["S. Bach"][Composer])
        self.assertEqual(found["S. Bach"][Conductor], [])
        self.assertEqual(
            found["vonkarajan"][Conductor], [self.dotted_play.conductor_id]
        )
        self.assertEqual(found["vonkarajan"][Orchestra], [self.plain_play.orchestra_id])
        self.assertEqual(len(found["vonkarajan"][Player]), 1)
        self.assertEqual(found["vonkarajan"][Composer], [])
        self.assertEqual(found["-"], {model: [] for model in found["-"]})
        self.assertEqual(len(found["-"]), 5)
        # Every name holding "a" spells it as typed ("Bach", "Karajan"): a broad
        # word puts no ids in the SQL IN list, since icontains finds those names.
        self.assertEqual(found["a"], {model: [] for model in found["a"]})
