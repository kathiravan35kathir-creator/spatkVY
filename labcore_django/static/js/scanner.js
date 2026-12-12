// Lab panel camera scanning with the browser's BarcodeDetector (Chrome / Android, Edge).
// Where it is not available the button stays hidden; phone camera apps can open label URLs directly.
(() => {
  const start = document.querySelector('[data-scan-start]');
  if (!start || !('BarcodeDetector' in window) || !navigator.mediaDevices) return;
  const box = document.querySelector('[data-scanner]');
  const video = document.querySelector('[data-scan-video]');
  const stopBtn = document.querySelector('[data-scan-stop]');
  const form = document.querySelector('[data-scan-form]');
  let stream = null; let running = false;
  start.hidden = false;
  const stop = () => { running = false; stream?.getTracks().forEach(t => t.stop()); stream = null; box.hidden = true; };
  const handle = (raw) => {
    const match = raw.match(/\/lab\/s\/([A-Za-z0-9-]+)\/?/);
    const code = (match ? match[1] : raw).trim().toUpperCase();
    stop();
    form.querySelector('input[name=q]').value = code;
    form.submit();
  };
  start.addEventListener('click', async () => {
    try {
      const detector = new window.BarcodeDetector({ formats: ['qr_code'] });
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      video.srcObject = stream; await video.play(); box.hidden = false; running = true;
      const tick = async () => {
        if (!running) return;
        try { const codes = await detector.detect(video); if (codes.length) return handle(codes[0].rawValue); } catch (e) { /* frame not ready */ }
        requestAnimationFrame(tick);
      };
      tick();
    } catch (error) { stop(); alert('Camera not available: ' + error.message); }
  });
  stopBtn.addEventListener('click', stop);
})();
