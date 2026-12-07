@echo off
rem Opens the Claude sessions page. Starts the local page server first if it is not running.
rem No console window stays open (pythonw). The server runs until log-off or the Stop server button on the page.
start "" pythonw "%~dp0tracker.py" serve
