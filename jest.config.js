module.exports = {
  modulePathIgnorePatterns: ["<rootDir>/backend/\\.venv/"],
  preset: "jest-expo",
  setupFilesAfterEnv: ["<rootDir>/jest.setup.js"]
};
