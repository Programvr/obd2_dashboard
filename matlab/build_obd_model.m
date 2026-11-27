function mdl = build_obd_model(csvfile)
%BUILD_OBD_MODEL  Genera obd_replay.slx que reproduce las lecturas OBD.
%   Uso:
%       build_obd_model                       % toma el CSV mas reciente
%       build_obd_model('ruta\obd_xxxx.csv')  % un CSV concreto
%
%   El modelo usa un reloj + una 1-D Lookup Table por PID (interpolacion
%   lineal, extrapolacion "clip" = mantiene el ultimo valor). Salidas:
%   un Outport por PID numerico capturado.
%
%   Despues de correr esto, exporta el FMU con:
%       export_obd_fmu            (si tienes FMU Builder / Compiler)
%   o Simulation > Save As > Export Model To > Standalone FMU.

    here = fileparts(mfilename('fullpath'));
    if nargin < 1 || isempty(csvfile)
        f = dir(fullfile(here, '..', 'exports', 'obd_*.csv'));
        assert(~isempty(f), ...
            ['No hay CSV en obd2_dashboard\exports\ — ' ...
             'exporta primero con el boton de descarga del dashboard.']);
        [~, ix] = max([f.datenum]);
        csvfile = fullfile(f(ix).folder, f(ix).name);
    end
    fprintf('Leyendo %s\n', csvfile);

    T = readtable(csvfile);
    % timestamp: ISO 'yyyy-MM-dd HH:mm:ss.SSSSSS' -> datetime -> segundos
    if ~isa(T.timestamp, 'datetime')
        T.timestamp = datetime(T.timestamp);
    end
    t = seconds(T.timestamp - T.timestamp(1));
    assert(numel(t) >= 2, 'El CSV tiene menos de 2 lecturas.');

    cols = T.Properties.VariableNames;
    cols(strcmp(cols, 'timestamp')) = [];

    keep = {}; data = {};
    for i = 1:numel(cols)
        v = T.(cols{i});
        if iscellstr(v) || isstring(v) || iscell(v)
            v = str2double(v);
        end
        v = double(v(:));
        if all(isnan(v))
            continue          % PID sin ningun dato numerico
        end
        % celdas vacias -> NaN -> hold del ultimo valor (zero-order hold)
        v = fillmissing(v, 'previous', 'EndValues', 'nearest');
        keep{end+1} = cols{i};   %#ok<AGROW>
        data{end+1} = v;         %#ok<AGROW>
    end
    fprintf('Senales: %s\n', strjoin(keep, ', '));

    % Vectores al workspace base (las LUTs los referencian por nombre)
    assignin('base', 'obd_t', t);
    for i = 1:numel(keep)
        assignin('base', ['obd_' keep{i}], data{i});
    end

    % ---- Construccion del modelo -----------------------------------
    mdl = 'obd_replay';
    if bdIsLoaded(mdl)
        close_system(mdl, 0);
    end
    new_system(mdl);
    set_param(mdl, 'StopTime', num2str(t(end)));

    add_block('simulink/Sources/Clock', [mdl '/Clock'], ...
              'Position', [30 30 60 60]);

    y = 30;
    for i = 1:numel(keep)
        name = keep{i};
        lut = sprintf('%s/LUT_%s', mdl, name);
        add_block('simulink/Lookup Tables/1-D Lookup Table', lut, ...
                  'Table', ['obd_' name], ...
                  'BreakpointsForDimension1', 'obd_t', ...
                  'ExtrapMethod', 'clip', ...   % mantiene extremos
                  'Position', [150 y 230 y+30]);
        out = sprintf('%s/out_%s', mdl, name);
        add_block('simulink/Sinks/Out1', out, ...
                  'Position', [300 y 330 y+30]);
        add_line(mdl, 'Clock/1', sprintf('LUT_%s/1', name), ...
                 'autorouting', 'on');
        add_line(mdl, sprintf('LUT_%s/1', name), ...
                 sprintf('out_%s/1', name), 'autorouting', 'on');
        y = y + 50;
    end

    save_system(mdl, fullfile(here, 'obd_replay'));
    fprintf('Modelo creado: %s.slx (%d senales, %.0f s)\n', ...
            fullfile(here, 'obd_replay'), numel(keep), t(end));
end
