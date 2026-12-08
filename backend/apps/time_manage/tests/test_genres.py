import datetime

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.time_manage.models import Composer, Music, Player, TimeInfo, TimeMusic
from apps.time_manage.stats import genre_for


class GenreRulesTests(SimpleTestCase):
    """Every rule and boundary of genre_for, which sorts plays on the 장르 charts."""

    def test_each_rule_and_boundary(self):
        cases = [
            # 1) A vocal role, even with surrounding spaces, or a vocal title term.
            ("세 개의 노래", False, [" 소프라노 "], "기타"),
            ("레퀴엠 라단조", True, [], "기타"),
            # 2) 교향곡 by title, though it has an orchestra and soloists.
            ("교향곡 제5번", True, ["피아노", "바이올린"], "교향곡"),
            # 3) 협주곡 by title without an orchestra, in Korean or mixed case.
            ("피아노 협주곡 제1번", False, [], "협주곡"),
            ("Violin Concerto in D", False, ["바이올린"], "협주곡"),
            # ... except "관현악을 위한 협주곡" with an orchestra and no soloist.
            ("관현악을 위한 협주곡", True, [], "관현악곡"),
            # 3) An orchestra and one soloist.
            ("랩소디", True, ["피아노"], "협주곡"),
            # 4) An orchestra and no soloist.
            ("세레나데", True, [], "관현악곡"),
            # 5) One player.
            ("파르티타", False, ["첼로"], "독주곡"),
            # 6) 2 to 8 players, counted per player, not per instrument.
            ("소나타", False, ["피아노", "피아노"], "실내악곡"),
            (
                "팔중주",
                False,
                ["바이올린"] * 4 + ["비올라"] * 2 + ["첼로"] * 2,
                "실내악곡",
            ),
            # 7) Everything else: 9 players, no players, or no data at all.
            ("구중주", False, ["바이올린"] * 9, "기타"),
            ("소나타", False, [], "기타"),
            (None, False, None, "기타"),
        ]
        for title, has_orchestra, instruments, genre in cases:
            with self.subTest(
                title=title, has_orchestra=has_orchestra, instruments=instruments
            ):
                self.assertEqual(genre_for(title, has_orchestra, instruments), genre)


class GenreThroughPlaysTests(APITestCase):
    """genre_of reads a play's players from plays_with_instruments."""

    def test_two_players_with_the_same_instrument_make_chamber_music(self):
        composer = Composer.objects.create(name="브람스")
        info = TimeInfo.objects.create(
            date=datetime.date(2024, 3, 4), time=1, arrival_time="09:30:00"
        )
        play = TimeMusic.objects.create(
            time=info,
            order=1,
            source="CD",
            music=Music.objects.create(composer=composer, title="헝가리 무곡집"),
        )
        play.players.set(
            [
                Player.objects.create(name=f"피아니스트 {n}", instrument="피아노")
                for n in (1, 2)
            ]
        )

        genres = self.client.get(reverse("stats-genres")).json()
        self.assertEqual(genres["total_plays"], 1)
        self.assertEqual(genres["labels"], ["실내악곡"])
        self.assertEqual(genres["values"], [1])

        diversity = self.client.get(reverse("stats-diversity")).json()
        self.assertEqual(diversity["summary"]["genre"]["labels"], ["실내악곡"])
        self.assertEqual(diversity["summary"]["genre"]["values"], [1])
