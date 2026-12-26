;+
; NAME:
;   FIT_TRANSIT_SINGLE
;
; PURPOSE:
;   Portable single-transit EXOFASTv2 runner compatible with:
;     - GDL v1.1+ on Linux / macOS / Windows WSL (load gdl_shims.pro first)
;     - Commercial IDL v8.5+ on Linux / macOS / Windows
;
;   Sets EXOFAST_PATH, ASTRO_DATA, and !PATH internally without modifying
;   system environment variables or any file inside upstream EXOFASTv2/.
;   Never modifies the original PRIORFILE; creates a runtime copy inside
;   the output directory whenever runtime priors (mpsun, e, omegadeg) are added.
;
; REQUIRED KEYWORDS:
;   tranpath    - Path to a single cleaned light curve (nYYYYMMDD.BAND.TEL.dat)
;   priorfile   - Path to the EXOFASTv2 prior file
;   prefix      - Output path prefix (e.g. '/path/to/out/Target.')
;
; OPTIONAL KEYWORDS:
;   exofast_dir     - Path to upstream EXOFASTv2 directory (default: getenv('EXOFAST_PATH'))
;   extra_lib_dirs  - String array of extra library paths (astrolib, coyote, etc.)
;   circular        - [1B] for circular orbit (default), [0B] for eccentric
;   nomist          - [1B] to disable MIST stellar tracks (default for single-transit TTV)
;   chen            - [0B] to disable Chen & Kipping (2017) M-R relation (default)
;   novcve          - [0B] (default) or [1B] (recommended when circular=[0B])
;   no_mass_guard   - Set /no_mass_guard to skip automatic 'mpsun 1e-6 0' when chen=[0B]
;                     and no mass/RV prior is present in priorfile
;   ecc_prior       - 2-element double array [value, width] for Gaussian prior on e
;   omega_prior     - 2-element double array [value, width] for Gaussian prior on omegadeg
;   exptime         - Exposure time in minutes for long-cadence integration (optional)
;   ninterp         - Number of supersampling steps for exptime (optional)
;   maxsteps        - Maximum MCMC steps (default: 5000L)
;   nthin           - Thinning factor (default: 5L)
;   ntemps          - Number of parallel tempering temperatures (default: 1L)
;   maxtime         - Maximum wall time in seconds (default: 900d0)
;   nthreads        - Number of threads (commercial IDL only; default: 1L)
;   rejectflatmodel - [1B] (default)
;   debug           - Forwarded to exofastv2
;   verbose         - Forwarded to exofastv2
;-

pro fit_transit_single, tranpath=tranpath, priorfile=priorfile, prefix=prefix, $
                        exofast_dir=exofast_dir, extra_lib_dirs=extra_lib_dirs, $
                        circular=circular, nomist=nomist, chen=chen, novcve=novcve, $
                        no_mass_guard=no_mass_guard, $
                        ecc_prior=ecc_prior, omega_prior=omega_prior, $
                        exptime=exptime, ninterp=ninterp, $
                        maxsteps=maxsteps, nthin=nthin, ntemps=ntemps, $
                        maxtime=maxtime, nthreads=nthreads, $
                        rejectflatmodel=rejectflatmodel, debug=debug, verbose=verbose

  if n_elements(tranpath) eq 0 or n_elements(priorfile) eq 0 or n_elements(prefix) eq 0 then begin
    message, 'tranpath, priorfile, and prefix are required!'
  endif

  if n_elements(exofast_dir) eq 0 or strtrim(exofast_dir, 2) eq '' then begin
    exofast_dir = getenv('EXOFAST_PATH')
  endif
  if strtrim(exofast_dir, 2) eq '' then begin
    message, 'EXOFASTv2 directory not set! Pass exofast_dir=... or set EXOFAST_PATH.'
  endif
  if ~file_test(exofast_dir, /directory) then begin
    message, 'EXOFASTv2 directory does not exist: ' + exofast_dir
  endif

  setenv, 'EXOFAST_PATH=' + exofast_dir
  if getenv('ASTRO_DATA') eq '' then begin
    setenv, 'ASTRO_DATA=' + exofast_dir + '/timing'
  endif

  search_paths = [exofast_dir, $
                  '/usr/share/gnudatalanguage/astrolib', $
                  '/usr/share/gnudatalanguage/coyote']
  if n_elements(extra_lib_dirs) gt 0 then begin
    search_paths = [search_paths, extra_lib_dirs]
  endif
  for i = 0, n_elements(search_paths) - 1 do begin
    pdir = strtrim(search_paths[i], 2)
    if pdir ne '' and file_test(pdir, /directory) then begin
      !PATH = expand_path('+' + pdir) + path_sep(/search_path) + !PATH
    endif
  endfor

  if n_elements(circular)        eq 0 then circular        = [1B]
  if n_elements(nomist)          eq 0 then nomist          = [1B]
  if n_elements(chen)            eq 0 then chen            = [0B]
  if n_elements(novcve)          eq 0 then novcve          = [0B]
  if n_elements(rejectflatmodel) eq 0 then rejectflatmodel = [1B]
  if n_elements(maxsteps)        eq 0 then maxsteps        = 5000L
  if n_elements(nthin)           eq 0 then nthin           = 5L
  if n_elements(ntemps)          eq 0 then ntemps          = 1L
  if n_elements(maxtime)         eq 0 then maxtime         = 900d0
  if n_elements(nthreads)        eq 0 then nthreads        = 1L

  out_dir = file_dirname(prefix)
  if ~file_test(out_dir, /directory) then file_mkdir, out_dir

  ;; Read original priorfile without modifying it
  has_mass_prior = 0B
  has_mass_start_only = 0B
  mass_start_name = ''
  openr, plun, priorfile, /get_lun
  pline = ''
  nplines = 0L
  while not eof(plun) do begin
    readf, plun, pline
    if nplines eq 0L then plines = [pline] else plines = [plines, pline]
    nplines++
    ptrim = strtrim(pline, 2)
    if ptrim ne '' and strmid(ptrim, 0, 1) ne '#' then begin
      ;; Strip inline comments before parsing tokens
      pclean = strtrim((strsplit(ptrim, '#', /extract))[0], 2)
      ptoks = strsplit(pclean, /extract)
      if n_elements(ptoks) ge 2 then begin
        raw_pname = strlowcase(ptoks[0])
        name_parts = strsplit(raw_pname, '_', /extract)
        base_pname = name_parts[0]
        is_planet0 = 0B
        if n_elements(name_parts) eq 1 then is_planet0 = 1B $
        else if name_parts[1] eq '0' then is_planet0 = 1B
        if is_planet0 and ( $
             base_pname eq 'mpsun' or base_pname eq 'mp' or $
             base_pname eq 'mpearth' or base_pname eq 'logmp' or $
             base_pname eq 'k' or base_pname eq 'logk' or $
             base_pname eq 'msini' or base_pname eq 'msiniearth') then begin
          has_mass_prior = 1B
          if n_elements(ptoks) eq 2 then begin
            has_mass_start_only = 1B
            mass_start_name = ptoks[0]
          endif
        endif
      endif
    endif
  endwhile
  free_lun, plun

  if has_mass_start_only and (chen[0] eq 0B) then begin
    print, 'WARNING: Mass parameter "' + mass_start_name + '" in priorfile has only a starting value (no uncertainty/bounds).'
    print, 'WARNING: With chen=[0B], planet mass may drift unconstrained! Add a Gaussian width (or 0 to fix), or remove it to use the negligible-mass guard.'
  endif

  ;; Guard against upstream mkss.pro bug: when chen=[0B] and no RV/mass prior exists,
  ;; mpsun can remain unconstrained and drift to brown-dwarf/stellar masses.
  need_mpsun = (chen[0] eq 0B) and (~has_mass_prior) and (~keyword_set(no_mass_guard))
  need_ecc   = (circular[0] eq 0B) and (n_elements(ecc_prior) eq 2)
  need_omega = (circular[0] eq 0B) and (n_elements(omega_prior) eq 2)

  run_priorfile = priorfile
  if need_mpsun or need_ecc or need_omega then begin
    run_priorfile = out_dir + path_sep() + '_runtime_' + file_basename(priorfile)
    openw, wlun, run_priorfile, /get_lun
    for i = 0L, n_elements(plines) - 1L do printf, wlun, plines[i]
    if need_mpsun then begin
      printf, wlun, '# Auto-added by fit_transit_single.pro (chen=0, no RV/mass prior): negligible planet mass'
      printf, wlun, 'mpsun 1e-6 0'
    endif
    if need_ecc then begin
      printf, wlun, '# Auto-added by fit_transit_single.pro: eccentricity Gaussian prior'
      printf, wlun, 'e ' + strtrim(ecc_prior[0], 2) + ' ' + strtrim(ecc_prior[1], 2)
    endif
    if need_omega then begin
      printf, wlun, '# Auto-added by fit_transit_single.pro: omegadeg Gaussian prior'
      printf, wlun, 'omegadeg ' + strtrim(omega_prior[0], 2) + ' ' + strtrim(omega_prior[1], 2)
    endif
    free_lun, wlun
  endif

  print, '============================================================'
  print, 'EXOFAST_PATH : ' + getenv('EXOFAST_PATH')
  print, 'TRANPATH     : ' + tranpath
  print, 'PRIORFILE    : ' + run_priorfile
  print, 'PREFIX       : ' + prefix
  print, 'CIRCULAR=' + strtrim(fix(circular[0]),2) + ' NOMIST=' + strtrim(fix(nomist[0]),2) + $
         ' CHEN=' + strtrim(fix(chen[0]),2) + ' NOVCVE=' + strtrim(fix(novcve[0]),2)
  print, 'MAXSTEPS=' + strtrim(maxsteps,2) + ' NTHIN=' + strtrim(nthin,2) + $
         ' NTEMPS=' + strtrim(ntemps,2) + ' MAXTIME=' + strtrim(maxtime,2) + $
         ' NTHREADS=' + strtrim(nthreads,2)
  print, '============================================================'

  if n_elements(exptime) gt 0 then begin
    if n_elements(ninterp) eq 0 then ninterp = [long(ceil(exptime[0] / 3.0d0)) > 1L]
    exofastv2, nplanets=1, $
               tranpath=tranpath, $
               priorfile=run_priorfile, $
               prefix=prefix, $
               circular=circular, $
               nomist=nomist, $
               chen=chen, $
               novcve=novcve, $
               rejectflatmodel=rejectflatmodel, $
               exptime=exptime, $
               ninterp=ninterp, $
               maxsteps=maxsteps, $
               nthin=nthin, $
               ntemps=ntemps, $
               maxtime=maxtime, $
               nthreads=nthreads, $
               debug=debug, $
               verbose=verbose
  endif else begin
    exofastv2, nplanets=1, $
               tranpath=tranpath, $
               priorfile=run_priorfile, $
               prefix=prefix, $
               circular=circular, $
               nomist=nomist, $
               chen=chen, $
               novcve=novcve, $
               rejectflatmodel=rejectflatmodel, $
               maxsteps=maxsteps, $
               nthin=nthin, $
               ntemps=ntemps, $
               maxtime=maxtime, $
               nthreads=nthreads, $
               debug=debug, $
               verbose=verbose
  endelse

end
