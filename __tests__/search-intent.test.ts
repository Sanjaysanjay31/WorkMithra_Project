import { domainOptions, parseHints } from '../lib/search-intent';

const today = new Date(2026, 11, 31, 20);
it.each([
  ['Plumber tomorrow within 3 km at 12:30 pm budget is 500', {date:'2027-01-01', time:'12:30', radius:'3', budget:'500'}],
  ['రేపు 4 కి.మీ ₹400 12am', {date:'2027-01-01', radius:'4', budget:'400',time:'00:00'}],
  ['आज 2 किमी 300 रुपये 13:45', {date:'2026-12-31', radius:'2', budget:'300', time:'13:45'}],
  ['2027-02-28 3.5 kilometres 6pm', {date:'2027-02-28',radius:'3.5',time:'18:00'}],
  ['today 9:00', {date:'2026-12-31',time:'09:00'}],
  ['2027-02-30 25:80 ₹10000001 101km', {}],
  ['₹1,500 phone 50089999', {}],
  ['कल 500 रुपये', {date:'2027-01-01', budget:'500'}],
  ['₹0 0 km 2020-01-01', {}],
] as const)('extracts explicit constraints in %s', (text, expected) => {
  expect(parseHints(text, today)).toEqual(expected);
});
it('accepts additional trades while bounding the provider prompt', () => {
  const options = domainOptions(['plumber,Welder','Invalid123','కుట్టు','x','Glazier;Driver;Mason;Roofer;Fitter']);
  expect(options.get('plumber')).toBe('Plumber');
  expect(options.get('welder')).toBe('Welder');
  expect(options.has('invalid123')).toBe(false);
  expect(options.size).toBe(16);
});
