const isRecord = (value: any): value is Record<string, any> =>
	!!value && typeof value === 'object' && !Array.isArray(value);

const isBlankDimension = (value: any) => value === '' || value === null || value === undefined;

export const isBlankImageCompressionSize = (value: any): boolean =>
	isRecord(value) && isBlankDimension(value.width) && isBlankDimension(value.height);

const withoutBlankDimensions = (value: Record<string, any>) =>
	Object.fromEntries(Object.entries(value).filter(([, dimension]) => !isBlankDimension(dimension)));

export const mergeUiSettings = (
	defaults: Record<string, any>,
	userSettings: Record<string, any>
): Record<string, any> => {
	const merged = { ...defaults };
	for (const [key, value] of Object.entries(userSettings)) {
		if (key === 'imageCompressionSize' && (value === null || isRecord(value))) {
			// A blank size is not a personal choice: it must not override the
			// admin default, and a blank dimension inherits the default one.
			const personal = value === null ? {} : withoutBlankDimensions(value);
			const defaultSize = isRecord(merged[key]) ? withoutBlankDimensions(merged[key]) : {};
			const size = { ...defaultSize, ...personal };
			if (Object.keys(size).length > 0) {
				merged[key] = size;
			} else {
				delete merged[key];
			}
			continue;
		}

		const defaultValue = merged[key];
		merged[key] =
			isRecord(defaultValue) && isRecord(value) ? mergeUiSettings(defaultValue, value) : value;
	}
	return merged;
};
