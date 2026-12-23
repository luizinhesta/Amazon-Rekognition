// Configuração do Frontend (ES module). Edite apiBaseUrl após implantar o API Gateway.
// Os limites abaixo são valores iniciais; o app.js pode sobrescrevê-los com GET /config.

export const apiBaseUrl = 'https://SEU_API_ID.execute-api.SUA_REGIAO.amazonaws.com';

export const limits = {
  maxBytes: 200 * 1024 * 1024, // 200 MiB
  maxDurationSeconds: 300,
};

export const params = {
  toleranceMs: 500,
  holdMs: 1500,
  challengeMs: 800,
  minConfidence: 90,
  pollIntervalMs: 5000,
};

export const config = { apiBaseUrl, limits, params };
export default config;
