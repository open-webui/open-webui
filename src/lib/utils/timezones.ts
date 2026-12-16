/** The city a time zone is named after: "Asia/Dubai" is Dubai. */
export const timeZoneCity = (timeZone: string) => timeZone.split('/').at(-1)!.replaceAll('_', ' ');

/** Every time zone by its city and common name, such as "Los Angeles, Pacific Time". */
export const getTimeZones = (language: string) =>
	['UTC', ...Intl.supportedValuesOf('timeZone').filter((timeZone) => timeZone !== 'UTC')].map(
		(timeZone) => {
			const name = new Intl.DateTimeFormat(language, { timeZone, timeZoneName: 'longGeneric' })
				.formatToParts()
				.find(({ type }) => type === 'timeZoneName')?.value;
			return { id: timeZone, name: [timeZoneCity(timeZone), name].filter(Boolean).join(', ') };
		}
	);
