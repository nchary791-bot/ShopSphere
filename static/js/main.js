// ShopSphere client-side interactions
document.addEventListener('DOMContentLoaded', () => {
    // Auto-dismiss transient alerts after 5 seconds when flagged
    const alerts = document.querySelectorAll('.alert[data-auto-dismiss="true"]');
    alerts.forEach((alertEl) => {
        window.setTimeout(() => {
            if (window.bootstrap && window.bootstrap.Alert) {
                window.bootstrap.Alert.getOrCreateInstance(alertEl).close();
            }
        }, 5000);
    });

    // Quantity stepper controls on Product Detail & Cart pages
    document.querySelectorAll('[data-qty-stepper]').forEach((stepper) => {
        const input = stepper.querySelector('input[type="number"]');
        const decrementBtn = stepper.querySelector('[data-qty-action="decrease"]');
        const incrementBtn = stepper.querySelector('[data-qty-action="increase"]');
        if (!input || !decrementBtn || !incrementBtn) return;

        const minVal = parseInt(input.getAttribute('min') || '1', 10);
        const maxVal = parseInt(input.getAttribute('max') || '99', 10);

        const clampValue = (val) => {
            if (Number.isNaN(val)) return minVal;
            return Math.min(Math.max(val, minVal), maxVal);
        };

        decrementBtn.addEventListener('click', () => {
            input.value = clampValue(parseInt(input.value, 10) - 1);
        });

        incrementBtn.addEventListener('click', () => {
            input.value = clampValue(parseInt(input.value, 10) + 1);
        });

        input.addEventListener('change', () => {
            input.value = clampValue(parseInt(input.value, 10));
        });
    });

    // Checkout: toggle inline new address fields & guard against double-click submit
    const newAddressSection = document.getElementById('newAddressSection');
    const addressRadios = document.querySelectorAll('[data-address-radio]');
    if (newAddressSection && addressRadios.length > 0) {
        const syncAddressVisibility = () => {
            const selected = document.querySelector('[data-address-radio]:checked');
            const showNew = selected && selected.value === 'new';
            newAddressSection.classList.toggle('d-none', !showNew);
        };
        addressRadios.forEach((radio) => {
            radio.addEventListener('change', syncAddressVisibility);
        });
        syncAddressVisibility();
    }

    const checkoutForm = document.querySelector('[data-checkout-form]');
    if (checkoutForm) {
        checkoutForm.addEventListener('submit', () => {
            const submitBtn = checkoutForm.querySelector('[data-submit-btn]');
            if (submitBtn && !submitBtn.disabled) {
                submitBtn.disabled = true;
                submitBtn.innerHTML =
                    '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Placing Order...';
            }
        });
    }
});
