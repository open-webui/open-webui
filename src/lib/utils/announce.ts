/** Reads a message to screen readers through the live region in the root layout. */
export const announce = (message: string) => {
	const region = document.getElementById('sr-announcer');
	if (!region) return;
	// Clear first, so the same message is read again.
	region.textContent = '';
	requestAnimationFrame(() => (region.textContent = message));
};
