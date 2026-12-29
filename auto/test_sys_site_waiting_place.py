"""Where the public page sends a driver for an automatic event row. The page cannot be changed.

For a "crowd leaving" card the page uses the row's own waiting place if it has one. If not, it
takes the FIRST venue in its own list, for the row's area, whose name appears inside the row's
name, and falls back to the area's usual waiting place. So a venue label that contains the
name of another venue listed earlier for the same area is sent to that other venue.

These checks hold a copy of the page's venue list (only the areas the updaters use, in the
page's order) and pin that every venue in places.VENUES that can raise a card is sent to
itself. No network and no clock.
"""
import re
import unittest

from . import places

# The page's venues for each area the updaters write events in, in the page's own order.
PAGE_VENUES = {
    "ot": ["Old Trafford", "Emirates Old Trafford (cricket, concerts to 50,000)", "O2 Victoria Warehouse"],
    "etihad": ["Etihad Stadium", "Co-op Live", "Hope Mill Theatre"],
    "vic": ["AO Arena", "Stoller Hall", "Hidden, Cheetham Hill", "The White Hotel, Salford",
            "Grosvenor Casino Bury New Road"],
    "picc": ["Depot Mayfield (Warehouse Project)", "O2 Apollo", "Manchester Academy", "Manchester Academy 2",
             "The Deaf Institute", "YES", "RNCM", "Palace Theatre", "Contact", "Sankeys", "FAC251", "Joshua Brooks",
             "Cruz 101, Gay Village", "Satan's Hollow", "XLR", "Progress Centre", "Canal Street bars, Gay Village"],
    "deansgate": ["Aviva Studios", "Manchester Central", "Bridgewater Hall", "Albert Hall", "O2 Ritz", "Gorilla",
                  "Opera House", "HOME", "The Comedy Store", "Amber's", "42's", "Ark Manchester", "The Loft", "IDRA",
                  "Albert's Schloss", "Deansgate Locks bars"],
    "sq": ["The Lowry, Salford Quays", "Salford Royal Hospital"],
    "heaton": ["Heaton Park", "Peninsula Stadium, Salford City"],
    "stock": ["Edgeley Park, Stockport", "Bask, Stockport", "Rockafellas, Stockport", "Stockport Plaza",
              "Holy Diver, Stockport", "Genting Casino Stockport"],
    "warr": ["Parr Hall, Warrington", "Buzz Bingo Warrington"],
    "dock": ["M&S Bank Arena", "Exhibition Centre Liverpool", "Cavern Club", "Liverpool Cruise Terminal"],
    "lime": ["Liverpool Empire", "Olympia", "O2 Academy Liverpool", "Royal Court", "Playhouse",
             "The Dome at Grand Central Hall"],
    "bburn": ["Ewood Park, Blackburn", "King George's Hall, Blackburn"],
    "bpool": ["Bloomfield Road, Blackpool", "Winter Gardens, Blackpool", "Grand Theatre, Blackpool",
              "Grosvenor Casino Blackpool", "Genting Casino Blackpool", "Lowther Pavilion, Lytham"],
}
# The page raises a card at weight 0.5, or at 0.41 when the finish is published.
CARD_WEIGHT = 0.41


def page_place(row):
    """The page's placeOf(): the row's own waiting place, else the first listed venue named in the row."""
    if len(row) > 6 and row[6]:
        return row[6]
    for name in PAGE_VENUES.get(row[1], []):
        if re.split(r"[,(]", name)[0].strip() in row[0]:
            return re.sub(r" \(.*\)", "", name)
    return None     # the page then uses the area's usual waiting place


class WaitingPlace(unittest.TestCase):
    def test_every_venue_that_can_raise_a_card_is_sent_to_itself(self):
        checked = 0
        for key, v in places.VENUES.items():
            if v["weight"] < CARD_WEIGHT:
                continue
            # A club space has no estimated finish, so give it a published one.
            row = (places.found_row("Some Act", key, "2027-06-12", "19:00")
                   or places.found_row("Some Act", key, "2027-06-12", "22:00", finish="04:00"))
            self.assertIsNotNone(row, key)
            place = page_place(row)
            self.assertIsNotNone(place, f"{key}: the page would fall back to the area's usual waiting place")
            if v.get("go"):
                self.assertEqual(place, v["go"], key)
            else:
                head = re.split(r"[,(]", place)[0].strip()
                self.assertEqual(head, v["label"], f"{key}: the page would send drivers to '{place}'")
            checked += 1
        self.assertGreater(checked, 12)

    def test_a_concert_at_the_cricket_ground_is_not_sent_to_the_football_ground(self):
        # "Old Trafford" comes first in the page's list for that area and is inside the cricket ground's
        # name, so without a waiting place of its own the card was headed "Old Trafford" (review S6).
        row = places.found_row("Some Act", "emirates_ot", "2027-06-12", "17:00")
        self.assertEqual(row[0], "Some Act, Emirates Old Trafford")
        self.assertEqual(page_place(row), "Emirates Old Trafford, Talbot Road, Manchester")
        self.assertEqual(page_place(row[:6]), "Old Trafford")             # what the page did with no waiting place
        self.assertGreaterEqual(row[4], 0.65)                             # a 'Major event' card, so it matters

    def test_areas_in_the_copy_cover_every_venue(self):
        for key, v in places.VENUES.items():
            if not v.get("go"):
                self.assertIn(v["zone"], PAGE_VENUES, key)


if __name__ == "__main__":
    unittest.main()
