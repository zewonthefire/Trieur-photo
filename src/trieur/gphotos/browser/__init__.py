"""Browser component: the only part of the module that talks to Google Photos.

``driver.py`` defines the narrow :class:`CloudDriver` interface, ``webdriver.py`` the
Google Photos logic over a page abstraction, ``playwright_driver.py`` the only module
that imports Playwright (on demand). Without Playwright, analysis and reports work.
"""
