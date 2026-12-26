;+
; NAME:
;   gdl_shims.pro
;
; PURPOSE:
;   Runtime compatibility wrappers for running upstream EXOFASTv2
;   (https://github.com/jdeast/EXOFASTv2) under open-source GDL v1.1+
;   without modifying any file inside the upstream EXOFASTv2 repository.
;
;   Load this file ONLY when running under GDL (do not compile under commercial IDL):
;     gdl -q -e ".compile gdl_shims.pro" ...
;
; INCLUDED SHIMS:
;   1. cmsave        - Uses GDL v1.1+ native SAVE instead of missing cmsvlib.
;   2. findvariable  - Adapted from upstream EXOFASTv2 (BSD 3-Clause,
;                      Copyright (c) 2017, jdeast; see THIRD_PARTY_LICENSES.md).
;                      Modified to use SIZE(..., /TYPE) for GDL's 1-element
;                      nested-structure SIZE() dimension difference.
;   3. exofast_fixps - Adapted from upstream EXOFASTv2 (BSD 3-Clause,
;                      Copyright (c) 2017, jdeast; see THIRD_PARTY_LICENSES.md).
;                      Modified to guard against missing single .ps files when
;                      GDL splits multi-page PostScript plots into .1.ps, .2.ps, etc.
;-

;; 1. GDL v1.1+ native SAVE wrapper for cmsave
pro cmsave, mcmcss, hotpars, hotchi2, filename=filename
  if n_params() ge 3 then begin
    save, mcmcss, hotpars, hotchi2, filename=filename
  endif else begin
    save, mcmcss, filename=filename
  endelse
end

;; 2. GDL v1.1+ size(..., /type) compatible findvariable
function findvariable, structure, varname, depth=depth, silent=silent, logname=logname, count=count
  tagname = 'fit'
  mapline = [-1,-1,-1,-1,-1,-1]

  varnames = strupcase(strsplit(varname,'_',/extract))
  if n_elements(varnames) eq 1 then varnames = [varnames,'0']

  ntags = n_tags(structure)
  for i=0L, ntags-1 do begin
    tp = size((structure.(i)), /type)
    if tp ne 10 and tp ne 8 then continue

    for j=0L, n_elements(structure.(i))-1 do begin
      tpj = size((structure.(i))[j], /type)

      if tpj eq 10 then begin
        if (structure.(i))[j] eq !null then continue
        if n_elements(depth) eq 0 then newdepth=[i,j]
        if n_elements(depth) eq 2 then newdepth=[depth,i,j]
        mapline = findvariable(*((structure.(i))[j]), varname, depth=newdepth, /silent, count=count)
        if mapline[0] ne -1 then return, mapline
        continue
      endif

      if tpj ne 8 then continue

      if ~tag_exist((structure.(i))[j], tagname, /top_level) then begin
        if n_elements(depth) eq 0 then newdepth=[i,j]
        if n_elements(depth) eq 2 then newdepth=[depth,i,j]
        mapline = findvariable((structure.(i))[j], varname, depth=newdepth, /silent, count=count)
        if mapline[0] ne -1 then return, mapline
        continue
      endif

      if strupcase((structure.(i))[j].label) ne varnames[0] then continue

      if n_elements(depth) eq 0 then depth = [i,j] $
      else depth = [depth,i,j]

      if n_elements(depth) ge 4 and depth[1] eq long(varnames[1]) then begin
        mapline[0:n_elements(depth)-1] = depth
        return, mapline
      endif else if count eq long(varnames[1]) then begin
        mapline[0:n_elements(depth)-1] = depth
        return, mapline
      endif else count++
    endfor
  endfor

  if mapline[0] eq -1 then begin
    if ~keyword_set(silent) then begin
      printandlog, 'WARNING: ' + varname + ' not found!', logname
    endif
  endif

  return, mapline
end

;; 3. Safe exofast_fixps for GDL multi-page split PS files (.1.ps, .2.ps, ...)
pro exofast_fixps, psname
  if ~file_test(psname) then return
  openr, lun, psname, /get_lun
  line = ''
  docxy = [0L,0L,0L,0L]
  newdocxy = [0L,0L,0L,0L]
  while not eof(lun) do begin
    readf, lun, line
    if strpos(line,'%%BoundingBox:') eq 0 then begin
      entries = strsplit(line,/extract)
      docxy = long(entries[1:4])
      newdocxy = docxy
    endif else if strpos(line,'%%PageBoundingBox:') eq 0 then begin
      entries = strsplit(line,/extract)
      pagexy = long(entries[1:4])
      if pagexy[3] gt docxy[3] then newdocxy[3] = pagexy[3]
    endif
  endwhile
  free_lun, lun
  if max(abs(docxy - newdocxy)) eq 0d0 then return
  newpsname = psname + '.bak.ps'
  file_copy, psname, newpsname, /overwrite
  openw, newlun, newpsname, /get_lun
  openr, oldlun, psname, /get_lun
  while not eof(oldlun) do begin
    readf, oldlun, line
    if strpos(line,'%%BoundingBox:') eq 0 then begin
      printf, newlun, '%%BoundingBox: ' + strjoin(strtrim(newdocxy,2),' ')
    endif else printf, newlun, line
  endwhile
  free_lun, newlun
  free_lun, oldlun
  file_move, newpsname, psname, /overwrite
end
