// Demo file — kept tiny so the hero demo is deterministic.
function add(a, b) {
    return a + b;
}

function multiply(a, b) {
    // BUG: returns the wrong value for negative inputs.
    return a * b;
}

module.exports = { add, multiply };
