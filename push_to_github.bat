@echo off
rem Usage: push_to_github.bat https://github.com/<you>/<repository>.git
rem Pushes this folder to an EMPTY GitHub repository as branch "main".
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  echo Usage: push_to_github.bat https://github.com/^<you^>/^<repository^>.git
  exit /b 1
)
where git >nul 2>nul
if errorlevel 1 (
  echo git is not installed. Install it from https://git-scm.com and run this again.
  exit /b 1
)
if exist .env echo Note: .env is listed in .gitignore and will not be uploaded.
if not exist .git git init -q
git checkout -q -B main
git config user.name >nul 2>nul
if errorlevel 1 git config user.name "SKYWARD owner"
git config user.email >nul 2>nul
if errorlevel 1 git config user.email "owner@users.noreply.github.com"
git add -A
git diff --cached --quiet
if errorlevel 1 (
  git commit -q -m "SKYWARD: reliability budget simulator"
) else (
  echo Nothing new to commit.
)
git remote get-url origin >nul 2>nul
if errorlevel 1 (
  git remote add origin %1
) else (
  git remote set-url origin %1
)
echo Pushing to %1
echo When asked for a password, paste a personal access token (not your account password).
git push -u origin main
if errorlevel 1 exit /b 1
echo Done.
endlocal
