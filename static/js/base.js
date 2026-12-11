// ********************************* base.html ******************************************
document.addEventListener('DOMContentLoaded', function () {
    const audio = document.getElementById('audio_button');
    const streamSelect = document.getElementById('stream-select');

    if (audio && streamSelect) {
        function changeStream(newSrc) {
            audio.pause();
            audio.src = newSrc;
            audio.load();
            audio.play().catch(e => console.warn('Автовоспроизведение заблокировано:', e));
        }

        streamSelect.addEventListener('change', function () {
            changeStream(this.value);
        });
    }

    const h1 = document.querySelector('h1');
    if (h1) {
        h1.addEventListener('mousemove', function (e) {
            const rect = h1.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const y = e.clientY - rect.top;
            h1.style.transform = `translate(${(x / rect.width - 0.5) * 200}px, ${(y / rect.height - 0.5) * 50}px)`;
        });

        h1.addEventListener('mouseleave', function () {
            h1.style.transform = 'translate(0, 0)';
        });
    }
});

