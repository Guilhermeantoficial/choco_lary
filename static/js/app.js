(function () {
    const productsScript = document.getElementById('products-data');
    const itemsList = document.getElementById('items-list');
    const addItemButton = document.getElementById('add-item');
    const totalElement = document.getElementById('order-total');
    const subtotalElement = document.getElementById('order-subtotal');
    const unitsElement = document.getElementById('order-units');
    const deliveryFeeInput = document.getElementById('delivery-fee');
    const deliveryFeeTotal = document.getElementById('delivery-fee-total');
    const orderTypeSelect = document.getElementById('order-type');
    const deliveryArea = document.getElementById('delivery-area');
    const deliveryTotalLine = document.getElementById('delivery-total-line');
    const quickAddButtons = document.querySelectorAll('[data-quick-add]');

    if (!productsScript || !itemsList || !addItemButton || !totalElement || !subtotalElement) {
        return;
    }

    const products = JSON.parse(productsScript.textContent || '[]');

    const toCurrency = (value) => {
        return new Intl.NumberFormat('pt-BR', {
            style: 'currency',
            currency: 'BRL'
        }).format(Number(value || 0));
    };

    const parseMoney = (value) => {
        const cleanValue = String(value || '0')
            .replace(/R\$/g, '')
            .replace(/\s/g, '')
            .replace(/\./g, '')
            .replace(',', '.');
        const parsed = Number(cleanValue);
        return Number.isFinite(parsed) ? parsed : 0;
    };

    const extractUnitsFromName = (name) => {
        const match = String(name || '').match(/(\d+)/);
        return match ? Number(match[1]) : 0;
    };

    const buildOptions = () => {
        return ['<option value="">Selecione um item</option>']
            .concat(products.map((product) => {
                return `<option value="${product.id}" data-price="${product.price}" data-units="${extractUnitsFromName(product.name)}">${product.name} · ${toCurrency(product.price)}</option>`;
            }))
            .join('');
    };

    const toggleDeliveryFee = () => {
        const isDelivery = orderTypeSelect && orderTypeSelect.value === 'entrega';
        if (deliveryArea) {
            deliveryArea.classList.toggle('is-hidden', !isDelivery);
        }
        if (deliveryTotalLine) {
            deliveryTotalLine.classList.toggle('is-hidden', !isDelivery);
        }
        if (!isDelivery && deliveryFeeInput) {
            deliveryFeeInput.value = '0,00';
        }
    };

    const updateGrandTotal = () => {
        let subtotal = 0;
        let totalUnits = 0;

        itemsList.querySelectorAll('.order-item-row').forEach((row) => {
            const select = row.querySelector('.product-select');
            const quantityInput = row.querySelector('.quantity-input');
            const totalField = row.querySelector('.item-total-value');
            const helperField = row.querySelector('.item-helper-value');
            const selectedOption = select.options[select.selectedIndex];
            const price = Number(selectedOption?.dataset?.price || 0);
            const units = Number(selectedOption?.dataset?.units || 0);
            const quantity = Number(quantityInput.value || 0);
            const itemSubtotal = price * quantity;
            subtotal += itemSubtotal;
            totalUnits += units * quantity;
            totalField.textContent = toCurrency(itemSubtotal);
            helperField.textContent = units > 0 ? `${units * quantity} docinhos` : 'Quantidade livre';
        });

        const fee = orderTypeSelect && orderTypeSelect.value === 'entrega'
            ? parseMoney(deliveryFeeInput?.value || '0')
            : 0;
        const total = subtotal + fee;

        subtotalElement.textContent = toCurrency(subtotal);
        if (unitsElement) {
            unitsElement.textContent = totalUnits > 0 ? `${totalUnits} un.` : '0 un.';
        }
        if (deliveryFeeTotal) {
            deliveryFeeTotal.textContent = toCurrency(fee);
        }
        totalElement.textContent = toCurrency(total);
    };

    const attachRowEvents = (row) => {
        row.querySelector('.remove-item').addEventListener('click', () => {
            row.remove();
            if (!itemsList.children.length) {
                addRow();
            }
            updateGrandTotal();
        });

        row.querySelector('.product-select').addEventListener('change', updateGrandTotal);
        row.querySelector('.quantity-input').addEventListener('input', updateGrandTotal);
    };

    const addRow = (selectedProductId = '') => {
        const row = document.createElement('div');
        row.className = 'order-item-row';
        row.innerHTML = `
            <label>
                <span>Combo ou produto</span>
                <select name="product_id[]" class="product-select" required>
                    ${buildOptions()}
                </select>
            </label>
            <label>
                <span>Quantidade</span>
                <input type="number" name="quantity[]" class="quantity-input" min="1" value="1" required>
            </label>
            <div class="order-item-total">
                <span>Resumo</span>
                <strong class="item-helper-value">0 un.</strong>
            </div>
            <div class="order-item-total">
                <span>Subtotal</span>
                <strong class="item-total-value">R$ 0,00</strong>
            </div>
            <button type="button" class="remove-item" aria-label="Remover item">✕</button>
        `;

        const select = row.querySelector('.product-select');
        if (selectedProductId) {
            select.value = String(selectedProductId);
        }

        attachRowEvents(row);
        itemsList.appendChild(row);
        updateGrandTotal();
        return row;
    };

    const addQuickProduct = (productId) => {
        const emptySelect = itemsList.querySelector('.product-select[value=""]');
        if (emptySelect) {
            emptySelect.value = String(productId);
            updateGrandTotal();
            return;
        }
        addRow(productId);
    };

    addItemButton.addEventListener('click', () => addRow());

    quickAddButtons.forEach((button) => {
        button.addEventListener('click', () => {
            addQuickProduct(button.dataset.quickAdd);
        });
    });

    if (orderTypeSelect) {
        orderTypeSelect.addEventListener('change', () => {
            toggleDeliveryFee();
            updateGrandTotal();
        });
    }

    if (deliveryFeeInput) {
        deliveryFeeInput.addEventListener('input', updateGrandTotal);
    }

    toggleDeliveryFee();
    addRow();
})();
