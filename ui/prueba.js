async function mostrarPrueba(motor) {
  api = motor;
  await visor({demo:true,carpeta:'demo',correo:'Demostración · Correos ficticios'});
  $('a-act').hidden=true;
  const primero=document.querySelector('#a-lista button');
  if (primero) primero.click();
}
window.addEventListener('pywebviewready',()=>mostrarPrueba(window.pywebview.api));
