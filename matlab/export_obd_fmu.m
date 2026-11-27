function fmu = export_obd_fmu(mdl)
%EXPORT_OBD_FMU  Exporta el modelo a un FMU (FMI 2.0, Co-Simulation).
%   Uso:  export_obd_fmu            % usa 'obd_replay'
%         export_obd_fmu('mi_modelo')
%
%   Requiere uno de:
%     - "FMU Builder" (add-on GRATIS: Home > Add-Ons > Get Add-Ons)
%       que instala la funcion exportToFMU + el codegen necesario.
%     - Simulink Compiler (export nativo desde la UI:
%       Simulation > Save As > Export Model To > Standalone FMU)
%
%   El .fmu queda junto al .slx. Para cargarlo en otro modelo:
%   bloque "FMU" (Simulink > User-Defined Functions) -> apuntar al .fmu.

    if nargin < 1, mdl = 'obd_replay'; end
    load_system(mdl);

    if exist('exportToFMU', 'file')
        % Opciones utiles: 'FMUType','CS'|'ME', 'FMIVersion','2.0'|'3.0',
        % 'CreateModelAfterGeneratingFMU',true (crea el bloque FMU)
        fmu = exportToFMU(mdl, 'FMUType', 'CS', ...
                          'CreateModelAfterGeneratingFMU', true);
        fprintf('FMU generado: %s\n', fmu);
    else
        error(['No se encontro exportToFMU.\n\n' ...
               'Instala "FMU Builder" desde Add-On Explorer ' ...
               '(Home > Add-Ons > Get Add-Ons > buscar "FMU Builder")\n' ...
               'o exporta manual: abre obd_replay.slx > Simulation > ' ...
               'Save As > Export Model To > Standalone FMU.']);
    end
end
