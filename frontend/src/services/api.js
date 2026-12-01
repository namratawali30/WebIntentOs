
import axios from "axios";

const api = axios.create({
  baseURL: "http://localhost:8000/api",
  timeout: 15000,
  headers: {
    "Content-Type": "application/json",
  },
});

export const parseIntent = async (prompt) => {
  const response = await api.post("/intents/parse", {
    prompt,
  });

  return response.data;
};

export default api;