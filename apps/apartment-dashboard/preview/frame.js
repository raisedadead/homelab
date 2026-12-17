const frame = document.querySelector('iframe');
const width = 1920;
const params = new URLSearchParams(location.search);
const height = params.has('webview') ? 1007 : 1080;

function fit() {
  frame.style.scale = Math.min(innerWidth / width, innerHeight / height);
}

frame.width = width;

frame.height = height;

fit();

window.addEventListener('resize', fit);

if (params.has('apartment')) {
  document.title = 'Apartment · Frame preview';
  frame.title = 'Interactive apartment dashboard';
  frame.src = '/apartment';
} else {
  frame.src = '/';
}
