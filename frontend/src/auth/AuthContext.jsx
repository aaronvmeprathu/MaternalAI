import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { clearAccessToken, setAccessToken, setRefreshHandler } from '../api/client.js'
import * as authApi from '../api/authApi.js'
import { AuthContext } from './authContext.js'

export function AuthProvider({ children }) {
  const [accessTokenState, setAccessTokenState] = useState(null)
  const [refreshTokenState, setRefreshTokenState] = useState(null)
  const refreshTokenRef = useRef(null)
  const [user, setUser] = useState(null)
  const [isLoading, setIsLoading] = useState(false)

  const clearSession = useCallback(() => {
    refreshTokenRef.current = null
    setAccessTokenState(null)
    setRefreshTokenState(null)
    setUser(null)
    clearAccessToken()
  }, [])

  const applyTokens = useCallback((tokens) => {
    refreshTokenRef.current = tokens.refresh_token
    setAccessTokenState(tokens.access_token)
    setRefreshTokenState(tokens.refresh_token)
    setAccessToken(tokens.access_token)
  }, [])

  const refreshAccessToken = useCallback(async () => {
    const currentRefreshToken = refreshTokenRef.current
    if (!currentRefreshToken) { clearSession(); return null }
    try {
      const tokens = await authApi.refresh(currentRefreshToken)
      applyTokens(tokens)
      return tokens.access_token
    } catch (error) {
      clearSession()
      throw error
    }
  }, [applyTokens, clearSession])

  useEffect(() => {
    setRefreshHandler(refreshAccessToken)
    return () => setRefreshHandler(null)
  }, [refreshAccessToken])

  const login = useCallback(async (email, password) => {
    setIsLoading(true)
    try {
      const tokens = await authApi.login(email, password)
      applyTokens(tokens)
      try {
        const currentUser = await authApi.getCurrentUser()
        setUser(currentUser)
        return currentUser
      } catch (error) {
        clearSession()
        throw error
      }
    } finally { setIsLoading(false) }
  }, [applyTokens, clearSession])

  const logout = useCallback(async () => {
    const currentRefreshToken = refreshTokenRef.current
    try { if (currentRefreshToken) await authApi.logout(currentRefreshToken) }
    finally { clearSession() }
  }, [clearSession])

  const value = useMemo(() => ({
    user,
    roles: user?.roles || [],
    isAuthenticated: Boolean(user && accessTokenState && refreshTokenState),
    isLoading,
    login,
    logout,
    clearSession,
  }), [user, accessTokenState, refreshTokenState, isLoading, login, logout, clearSession])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

