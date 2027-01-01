@echo off
chcp 65001 >nul
cd /d "%~dp0"
:menu
echo.
echo  ===== KURUS OYUN MOTORU =====
echo  1) Teşhis (kurulum + mağaza bağlantıları)
echo  2) Hızlı deneme (mağaza başına 300 oyun)
echo  3) TAM tarama (~20 dk altı: popüler oyunlar her seferinde, Steam uzun kuyruğu dönüşümlü)
echo  4) Siteyi aç (tarayıcıda arama / filtre)
echo  5) Veritabanı özeti
echo  6) CANLI MOD: siteyi aç + her 2 saatte bir otomatik tara
echo  7) Hızlı tarama (popüler oyunlar, birkaç dakika)
echo  8) Yayın klasörü hazırla (dist/)
echo  9) Steam'in TUM listesini tara (yavaş: 60+ dk, nadiren gerekir)
echo  10) E-Pin fiyatlarını güncelle (Valorant VP, Robux, PUBG UC, LoL RP ...)
echo  11) E-Pin mağazalarını yeniden keşfet (adresler değiştiyse)
echo  0) Çıkış
set /p c="Seçim: "
if "%c%"=="1" py main.py doctor
if "%c%"=="2" py main.py scrape --max-games 300
if "%c%"=="3" py main.py scrape
if "%c%"=="4" py main.py serve
if "%c%"=="5" py main.py stats
if "%c%"=="6" py main.py canli
if "%c%"=="7" py main.py scrape --quick
if "%c%"=="8" py main.py build
if "%c%"=="9" py main.py scrape --steam-hepsi
if "%c%"=="10" py main.py epin
if "%c%"=="11" py main.py epin --kur
if "%c%"=="0" exit /b
goto menu
