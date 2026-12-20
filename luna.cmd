@echo off
title L.U.N.A. launcher
set "HERE=%~dp0"
if not exist "%HERE%apps\luna-desktop\dist-electron\main.cjs" (
  echo Building L.U.N.A. desktop for the first time...
  pushd "%HERE%apps\luna-desktop"
  call npm run build
  popd
)
pushd "%HERE%apps\luna-desktop"
call npx electron .
popd
