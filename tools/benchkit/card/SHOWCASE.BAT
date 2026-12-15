@ECHO OFF
REM SPDX-License-Identifier: MIT
REM Fractint showcase: four classic images at 1600x1200, 256 colours, rendered to Fractint's
REM disk video (no VGA needed), saved as GIFs in \RESULTS. Unattended; can take many hours.
REM Best under boot choice 2 (HIMEM gives Fractint 2 MB to render into).
REM SHOWCASE Q renders the same four at 800x600 instead (about 4x faster).
SET V=AF8
IF "%1"=="Q" SET V=AF5
IF "%1"=="q" SET V=AF5
SET L=\RESULTS\SHOWCASE.LOG
C:
CD \FRACTINT
ECHO ==== SHOWCASE, mode %V%, choice %CONFIG%>> %L%
ECHO 1/4 FieryMandelbrot (integer maths)
ECHO ---- 1 FieryMandelbrot start ---->> %L%
ECHO.|TIME>> %L%
FRACTINT @pars\fractint.par/FieryMandelbrot batch=yes video=%V% overwrite=yes savename=\RESULTS\SHOW1
ECHO.|TIME>> %L%
ECHO 2/4 Rich8z3, the Fractal Creations cover (80287)
ECHO ---- 2 Rich8z3 start ---->> %L%
ECHO.|TIME>> %L%
FRACTINT @pars\fractint.par/Rich8z3 batch=yes video=%V% overwrite=yes savename=\RESULTS\SHOW2
ECHO.|TIME>> %L%
ECHO 3/4 Lambdafn, an inversion (80287)
ECHO ---- 3 Lambdafn start ---->> %L%
ECHO.|TIME>> %L%
FRACTINT @pars\fractint.par/Lambdafn batch=yes video=%V% overwrite=yes savename=\RESULTS\SHOW3
ECHO.|TIME>> %L%
ECHO 4/4 Filament, a deep Mandelbrot zoom (80287)
ECHO ---- 4 Filament start ---->> %L%
ECHO.|TIME>> %L%
FRACTINT @pars\fractint.par/Filament batch=yes video=%V% overwrite=yes savename=\RESULTS\SHOW4
ECHO.|TIME>> %L%
ECHO ---- SHOWCASE complete ---->> %L%
CD \
ECHO SHOWCASE done: \RESULTS\SHOW1.GIF to SHOW4.GIF, times in \RESULTS\SHOWCASE.LOG
SET V=
SET L=
