function alert_sweetalert(args) {
    if (!args.hasOwnProperty('type')) {
        args.type = 'success';
    }
    if (!args.hasOwnProperty('title')) {
        args.title = 'Notificación';
    }
    if (args.hasOwnProperty('message')) {
        args.html = '';
    } else {
        args.message = '';
    }
    if (!args.hasOwnProperty('timer')) {
        args.timer = null;
    }
    Swal.fire({
        icon: args.type,
        title: args.title,
        text: args.message,
        html: args.html,
        grow: true,
        showCloseButton: true,
        allowOutsideClick: true,
        timer: args.timer
    }).then((result) => {
        args.callback();
    });
}

function message_error(message) {
    var content = message;
    if (typeof (message) === "object") {
        content = JSON.stringify(message);
    }
    alert_sweetalert({
        'title': 'Error',
        'type': 'error',
        'message': content,
        'timer': 2000,
        'callback': function () {
        }
    });
}

function loading(args) {
    if (!args.hasOwnProperty('fontawesome')) {
        args.fontawesome = 'fas fa-circle-notch fa-spin';
    }
    $.LoadingOverlay("show", {
        image: "",
        fontawesome: args.fontawesome,
        custom: $("<div>", {
            css: {
                'font-family': "'Source Sans Pro', 'Helvetica Neue', Helvetica, Arial, sans-serif'",
                'font-size': '16px',
                'font-weight': 'normal',
                'text-align': 'center',
                'position': 'absolute',
                'top': '36%',
                'width': '100%',
            },
            text: args.text
        })
    });
}

// Envío que se quedó sin respuesta de la aplicación (sin conexión, corte a medias, tiempo agotado o servidor intermedio
// caído): no se sabe si quedó guardado. Un formulario con clave del envío («clave_envio», o «clave» en cobros y pagos) se
// puede repetir tal cual: el servidor responde con lo ya guardado y no crea otro (CONTRATO clave del envío).
function envio_sin_respuesta(jqXHR, textStatus) {
    return textStatus === 'timeout' || jqXHR.status === 0 || [502, 503, 504].indexOf(jqXHR.status) !== -1;
}

function aviso_envio_sin_respuesta(params, reintentar) {
    var clave = (params instanceof FormData) ? (params.get('clave_envio') || params.get('clave') || '') : '';
    var con_clave = /^[0-9a-f]{32}$/.test(String(clave));
    Swal.fire({
        icon: 'warning',
        title: 'Sin respuesta del servidor',
        text: con_clave
            ? 'No se pudo confirmar el envío por un problema de conexión. No recargue ni cierre esta página: cuando vuelva la conexión, pulse «Reintentar». Si ya quedó guardado, no se creará otro.'
            : 'No se pudo confirmar el envío por un problema de conexión. Antes de repetirlo, revise en el listado si ya quedó guardado.',
        showCloseButton: true,
        showCancelButton: con_clave,
        confirmButtonText: con_clave ? 'Reintentar' : 'Aceptar',
        cancelButtonText: 'Cerrar',
        allowOutsideClick: false
    }).then(function (result) {
        if (con_clave && result.isConfirmed) {
            reintentar();
        }
    });
}

function submit_with_formdata(args) {
    if (!args.hasOwnProperty('type')) {
        args.type = 'type';
    }
    if (!args.hasOwnProperty('theme')) {
        args.theme = 'material';
    }
    if (!args.hasOwnProperty('title')) {
        args.title = 'Confirmación';
    }
    if (!args.hasOwnProperty('icon')) {
        args.icon = 'fas fa-info-circle';
    }
    if (!args.hasOwnProperty('content')) {
        args.content = '¿Esta seguro de realizar la siguiente acción?';
    }
    if (!args.hasOwnProperty('pathname')) {
        args.pathname = pathname;
    }
    $.confirm({
        type: args.type,
        theme: args.theme,
        title: args.title,
        icon: args.icon,
        content: args.content,
        columnClass: 'small',
        typeAnimated: true,
        cancelButtonClass: 'btn-primary',
        draggable: true,
        dragWindowBorder: false,
        buttons: {
            info: {
                text: "Si",
                btnClass: 'btn-primary',
                action: function enviar() {
                    $.ajax({
                        url: args.pathname,
                        data: args.params,
                        type: 'POST',
                        dataType: 'json',
                        headers: {
                            'X-CSRFToken': csrftoken
                        },
                        processData: false,
                        contentType: false,
                        beforeSend: function () {
                            loading({'text': '...'});
                        },
                        success: function (request) {
                            if (!request.hasOwnProperty('error')) {
                                if (args.hasOwnProperty('success')) {
                                    args.success(request);
                                } else {
                                    location.href = $(args.form).attr('data-url');
                                }
                                return false;
                            }
                            message_error(request.error);
                        },
                        error: function (jqXHR, textStatus, errorThrown) {
                            if (envio_sin_respuesta(jqXHR, textStatus)) {
                                aviso_envio_sin_respuesta(args.params, enviar);
                                return;
                            }
                            message_error((jqXHR.responseJSON && jqXHR.responseJSON.error) || (errorThrown + ' ' + textStatus));
                        },
                        complete: function () {
                            $.LoadingOverlay("hide");
                        }
                    });
                }
            },
            danger: {
                text: "No",
                btnClass: 'btn-red',
                action: function () {

                }
            },
        }
    });
}

function dialog_action(args) {
    if (!args.hasOwnProperty('type')) {
        args.type = 'type';
    }
    if (!args.hasOwnProperty('theme')) {
        args.theme = 'material';
    }
    if (!args.hasOwnProperty('title')) {
        args.title = 'Confirmación';
    }
    if (!args.hasOwnProperty('icon')) {
        args.icon = 'fas fa-info-circle';
    }
    if (!args.hasOwnProperty('content')) {
        args.content = '¿Esta seguro de realizar la siguiente acción?';
    }
    $.confirm({
        type: args.type,
        theme: args.theme,
        title: args.title,
        icon: args.icon,
        content: args.content,
        columnClass: 'small',
        typeAnimated: true,
        cancelButtonClass: "btn-primary",
        draggable: true,
        dragWindowBorder: false,
        buttons: {
            info: {
                text: "Si",
                btnClass: 'btn-primary',
                action: function () {
                    args.success();
                }
            },
            danger: {
                text: "No",
                btnClass: 'btn-red',
                action: function () {
                    args.cancel();
                }
            },
        }
    });
}

function validate_text_box(args) {
    if (!args.hasOwnProperty('type')) {
        args.type = 'numbers';
    }
    var key = args.event.keyCode || args.event.which;
    var numbers = (key > 47 && key < 58) || key === 8;
    var numbers_spaceless = key > 47 && key < 58;
    var letters = !((key !== 32) && (key < 65) || (key > 90) && (key < 97) || (key > 122 && key !== 241 && key !== 209 && key !== 225 && key !== 233 && key !== 237 && key !== 243 && key !== 250 && key !== 193 && key !== 201 && key !== 205 && key !== 211 && key !== 218)) || key === 8;
    var letters_spaceless = !((key < 65) || (key > 90) && (key < 97) || (key > 122 && key !== 241 && key !== 209 && key !== 225 && key !== 233 && key !== 237 && key !== 243 && key !== 250 && key !== 193 && key !== 201 && key !== 205 && key !== 211 && key !== 218)) || key === 8;
    var decimals = ((key > 47 && key < 58) || key === 8 || key === 46);

    switch (args.type) {
        case "numbers":
            return numbers;
        case "numbers_spaceless":
            return numbers_spaceless;
        case "letters":
            return letters;
        case "numbers_letters":
            return numbers || letters;
        case "letters_spaceless":
            return letters_spaceless;
        case "decimals":
            return decimals;
    }
    return true;
}

function load_image(args) {
    if (!args.hasOwnProperty('alt')) {
        args.alt = '';
    }
    Swal.fire({
        imageUrl: args.url,
        imageWidth: '100%',
        imageHeight: 250,
        imageAlt: args.alt,
        animation: false
    })
}

function validate_dni_ruc(numero) {
    if (numero === '9999999999999') {
        return true;
    }
    var suma = 0;
    var residuo = 0;
    var pri = false;
    var pub = false;
    var nat = false;
    var numeroProvincias = 22;
    var modulo = 11;

    /* Verifico que el campo no contenga letras */
    var ok = 1;
    for (i = 0; i < numero.length && ok == 1; i++) {
        var n = parseInt(numero.charAt(i));
        if (isNaN(n)) ok = 0;
    }
    if (ok == 0) {
        alert("No puede ingresar caracteres en el número");
        return false;
    }

    if (numero.length < 10) {
        console.log('El número ingresado no es válido');
        return false;
    }

    /* Los primeros dos digitos corresponden al codigo de la provincia */
    provincia = numero.substr(0, 2);
    if (provincia < 1 || provincia > numeroProvincias) {
        console.log('El código de la provincia (dos primeros dígitos) es inválido');
        return false;
    }

    /* Aqui almacenamos los digitos de la cedula en variables. */
    d1 = numero.substr(0, 1);
    d2 = numero.substr(1, 1);
    d3 = numero.substr(2, 1);
    d4 = numero.substr(3, 1);
    d5 = numero.substr(4, 1);
    d6 = numero.substr(5, 1);
    d7 = numero.substr(6, 1);
    d8 = numero.substr(7, 1);
    d9 = numero.substr(8, 1);
    d10 = numero.substr(9, 1);

    /* El tercer digito es: */
    /* 9 para sociedades privadas y extranjeros   */
    /* 6 para sociedades publicas */
    /* menor que 6 (0,1,2,3,4,5) para personas naturales */

    if (d3 == 7 || d3 == 8) {
        alert('El tercer dígito ingresado es inválido');
        return false;
    }

    /* Solo para personas naturales (modulo 10) */
    if (d3 < 6) {
        nat = true;
        p1 = d1 * 2;
        if (p1 >= 10) p1 -= 9;
        p2 = d2 * 1;
        if (p2 >= 10) p2 -= 9;
        p3 = d3 * 2;
        if (p3 >= 10) p3 -= 9;
        p4 = d4 * 1;
        if (p4 >= 10) p4 -= 9;
        p5 = d5 * 2;
        if (p5 >= 10) p5 -= 9;
        p6 = d6 * 1;
        if (p6 >= 10) p6 -= 9;
        p7 = d7 * 2;
        if (p7 >= 10) p7 -= 9;
        p8 = d8 * 1;
        if (p8 >= 10) p8 -= 9;
        p9 = d9 * 2;
        if (p9 >= 10) p9 -= 9;
        modulo = 10;
    }

        /* Solo para sociedades publicas (modulo 11) */
    /* Aqui el digito verficador esta en la posicion 9, en las otras 2 en la pos. 10 */
    else if (d3 == 6) {
        pub = true;
        p1 = d1 * 3;
        p2 = d2 * 2;
        p3 = d3 * 7;
        p4 = d4 * 6;
        p5 = d5 * 5;
        p6 = d6 * 4;
        p7 = d7 * 3;
        p8 = d8 * 2;
        p9 = 0;
    }

    /* Solo para entidades privadas (modulo 11) */
    else if (d3 == 9) {
        pri = true;
        p1 = d1 * 4;
        p2 = d2 * 3;
        p3 = d3 * 2;
        p4 = d4 * 7;
        p5 = d5 * 6;
        p6 = d6 * 5;
        p7 = d7 * 4;
        p8 = d8 * 3;
        p9 = d9 * 2;
    }

    suma = p1 + p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9;
    residuo = suma % modulo;

    /* Si residuo=0, dig.ver.=0, caso contrario 10 - residuo*/
    digitoVerificador = residuo == 0 ? 0 : modulo - residuo;

    /* ahora comparamos el elemento de la posicion 10 con el dig. ver.*/
    if (pub == true) {
        if (digitoVerificador != d9) {
            console.log('El ruc de la empresa del sector público es incorrecto.');
            return false;
        }
        /* El ruc de las empresas del sector publico terminan con 0001*/
        if (numero.substr(9, 4) != '0001') {
            console.log('El ruc de la empresa del sector público debe terminar con 0001');
            return false;
        }
    } else if (pri == true) {
        if (digitoVerificador != d10) {
            console.log('El ruc de la empresa del sector privado es incorrecto.');
            return false;
        }
        if (numero.substr(10, 3) != '001') {
            console.log('El ruc de la empresa del sector privado debe terminar con 001');
            return false;
        }
    } else if (nat == true) {
        if (digitoVerificador != d10) {
            console.log('El número de cédula de la persona natural es incorrecto.');
            return false;
        }
        if (numero.length > 10 && numero.substr(10, 3) != '001') {
            console.log('El ruc de la persona natural debe terminar con 001');
            return false;
        }
    }
    return true;
}

// Identificación del comprador con las mismas reglas que el servidor (core/pos/clientes.py, core/login/identificacion.py).
function es_identificacion_extranjera(tipo) {
    return tipo === '06' || tipo === '08';
}

function cedula_valida(cedula) {
    if (!/^\d{10}$/.test(cedula)) {
        return false;
    }
    var provincia = parseInt(cedula.substr(0, 2), 10);
    if (!((provincia >= 1 && provincia <= 24) || provincia === 30) || parseInt(cedula.charAt(2), 10) >= 6) {
        return false;
    }
    var total = 0;
    [2, 1, 2, 1, 2, 1, 2, 1, 2].forEach(function (coeficiente, i) {
        var producto = parseInt(cedula.charAt(i), 10) * coeficiente;
        total += producto > 9 ? producto - 9 : producto;
    });
    return (10 - total % 10) % 10 === parseInt(cedula.charAt(9), 10);
}

function ruc_valido(ruc) {
    if (!/^\d{13}$/.test(ruc)) {
        return false;
    }
    var provincia = parseInt(ruc.substr(0, 2), 10);
    if (!((provincia >= 1 && provincia <= 24) || provincia === 30)) {
        return false;
    }
    var tipo = parseInt(ruc.charAt(2), 10);
    if (tipo < 6) {
        return cedula_valida(ruc.substr(0, 10)) && ruc.substr(10) !== '000';
    }
    if (tipo === 6) {
        return ruc.substr(9) !== '0000';
    }
    return tipo === 9 && ruc.substr(10) !== '000';
}

function identificacion_valida(tipo, numero) {
    if (es_identificacion_extranjera(tipo)) {
        return /^[A-Z0-9][A-Z0-9 -]{1,18}[A-Z0-9]$/.test(numero.trim().replace(/\s+/g, ' ').toUpperCase());
    }
    numero = numero.replace(/\s/g, '');
    if (tipo === '07') {
        return numero === '9999999999999';
    }
    if (numero === '9999999999999') {
        return false;
    }
    if (tipo === '05') {
        return cedula_valida(numero);
    }
    if (tipo === '04') {
        return ruc_valido(numero);
    }
    return true;
}

// Empresa con la que se armó la página (<meta name="fpa-empresa">, templates/base.html): cada petición AJAX de jQuery al
// mismo sitio la manda en X-FPA-Empresa y, si en otra pestaña se cambió de empresa, el servidor responde 409
// empresa_cambiada sin datos de la empresa activa (core/tenancy/pestanas.py). El aviso va después de los manejadores de
// cada pantalla (que pueden mostrar su propio mensaje) y no se cierra solo.
if (window.jQuery) {
    jQuery.ajaxPrefilter(function (options, original, jqXHR) {
        var meta = document.querySelector('meta[name="fpa-empresa"]');
        if (options.crossDomain || !meta || !meta.content) {
            return;
        }
        jqXHR.setRequestHeader('X-FPA-Empresa', meta.content);
        jqXHR.fail(function (xhr) {
            var cuerpo = xhr.responseJSON;
            if (!cuerpo) {
                try { cuerpo = JSON.parse(xhr.responseText); } catch (e) { cuerpo = {}; }
            }
            if (xhr.status !== 409 || !cuerpo || cuerpo.codigo !== 'empresa_cambiada') {
                return;
            }
            window.setTimeout(function () {
                alert_sweetalert({'type': 'warning', 'title': 'Vuelve a cargar la página', 'message': cuerpo.error, 'callback': function () {}});
            }, 0);
        });
    });
}
