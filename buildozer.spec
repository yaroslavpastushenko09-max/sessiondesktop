[app]
title = Session Desktop
package.name = sessiondesktop
package.domain = org.sessiondesktop
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json
source.exclude_dirs = tests,bin,.buildozer,.github
version = 1.0.0
# ffpyplayer потрібен для вбудованого відеоплеєра (збирається довго). Якщо збірка падає - приберіть його зі списку:
# відео тоді не відтворюватиметься, решта працює.
requirements = python3,kivy==2.3.0,telethon,pyaes,rsa,pyasn1,sqlite3,openssl,android,pyjnius,ffpyplayer
icon.filename = %(source.dir)s/icon.png
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 33
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a
android.accept_sdk_license = True
android.allow_backup = False

[buildozer]
log_level = 2
warn_on_root = 1
