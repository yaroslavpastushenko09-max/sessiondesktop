[app]
title = Session Desktop
package.name = sessiondesktop
package.domain = org.sessiondesktop
source.dir = .
source.include_exts = py,png,jpg,jpeg,kv,atlas,json,ttf,otf,gif,webp
source.exclude_dirs = tests,bin,.buildozer,.github
version = 1.0.0
requirements = python3,kivy==2.3.0,telethon,pyaes,rsa,pyasn1,sqlite3,openssl,android,pyjnius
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
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
