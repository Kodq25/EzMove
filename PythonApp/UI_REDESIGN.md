# Current UI: Home / Route / Menu

The Python navigation matches Java bottom_nav_menu.xml: HOME, ROUTE, MENU.
Home provides destination search, local suggestions, location and route action.
Route contains the map, route summary, Start, Follow, North up and End route.
Menu opens Places, History and Settings; Back from these returns to Menu.

Removed: floating map toolbar, draggable sheet and animation, five-tab layout,
Explore module, map-center selection handler and unused icon branches/imports.
Themes, saved places/history, preview/start, Firebase and GPS remain supported.

Validation: 37 tests and desktop smoke pass. Current build is dual ARM.
