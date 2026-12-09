# Record with scripts/record_demo.sh, which starts the mock camera and sets AMCREST_PORT.
Output "assets/demo.gif"
Output "assets/demo_frames.png"

Set FontSize 12
Set Width 1150
Set Height 440
Set Padding 15
Set Theme "Catppuccin Mocha"
Set TypingSpeed 25ms

Hide
Type "export PATH=$PWD/demo/bin:$PATH"
Enter
Type "export PS1='$ '"
Enter
Type "clear"
Enter
Show

Sleep 300ms
Type "amcrest-downloader --host 192.168.1.100 -u admin --start 2026-09-09T08:00:00 --end 2026-09-09T08:30:00 --list-only"
Sleep 300ms
Enter

Sleep 2500ms

Type "amcrest-downloader --host 192.168.1.100 -u admin --start 2026-09-09T08:00:00 --end 2026-09-09T08:30:00 --output-file morning_clip.mp4"
Sleep 300ms
Enter

Sleep 3s

Hide
Type "rm -f morning_clip.mp4"
Enter
Sleep 500ms
