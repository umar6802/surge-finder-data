"""The list of sources, in the order they run.

Order matters a little: when two sources describe the same thing, the one that ran
first keeps its row. Official venue pages therefore come before Ticketmaster.
A source whose key has not been added yet is simply skipped.
"""
from .src_albert_hall import AlbertHall
from .src_bank_holidays import BankHolidays
from .src_bods_trams import BodsTrams
from .src_bridgewater_hall import BridgewaterHall
from .src_football import FootballFixtures
from .src_king_georges_hall import KingGeorgesHall
from .src_manchester_central import ManchesterCentral
from .src_nh_live import NhLive
from .src_nh_planned import NhPlanned
from .src_parr_hall import ParrHall
from .src_rail_boards import RailBoards
from .src_rail_incidents import RailIncidents
from .src_sale_sharks import SaleSharks
from .src_stockport_plaza import StockportPlaza
from .src_ticketmaster import Ticketmaster
from .src_warehouse_project import WarehouseProject

SOURCES = [
    # every 15 minutes
    RailIncidents(),      # needs RAIL_INCIDENTS_KEY
    BodsTrams(),
    RailBoards(),         # needs RAIL_BOARDS_KEY
    NhLive(),             # needs NH_API_KEY
    # six times a day
    NhPlanned(),
    # once a day
    BankHolidays(),
    FootballFixtures(),   # works without a key; FOOTBALL_DATA_KEY adds the Championship clubs
    ManchesterCentral(),
    WarehouseProject(),
    AlbertHall(),
    BridgewaterHall(),
    StockportPlaza(),
    ParrHall(),
    KingGeorgesHall(),
    SaleSharks(),
    # six times a day, and last so that a venue's own page wins over the ticket seller's listing
    Ticketmaster(),       # needs TICKETMASTER_KEY
]
