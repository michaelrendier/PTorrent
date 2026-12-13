"""Every window, in the order of the web page's sidebar (the map). ``g`` lists them; the number keys pick the first nine."""
from .win_library import CustodyWindow, EditWindow, PhonebookWindow, SeedingWindow
from .win_people import FriendsWindow, ProfileWindow, RequestsWindow, UsersWindow
from .win_system import HelpWindow, SettingsWindow
from .windows import JobsWindow, LogWindow

WINDOWS = [("Jobs", JobsWindow), ("Seeding", SeedingWindow), ("Create / edit", EditWindow), ("Phonebook", PhonebookWindow), ("Custody chain", CustodyWindow),
           ("Access requests", RequestsWindow), ("Friends", FriendsWindow), ("Users & identity", UsersWindow), ("Profile", ProfileWindow), ("Settings", SettingsWindow),
           ("Log", LogWindow), ("Help", HelpWindow)]
