import {
  Button,
  Masthead,
  MastheadMain,
  MastheadBrand,
  MastheadContent,
  Nav,
  NavItem,
  NavList,
} from '@patternfly/react-core'
import { useLocation, Link } from 'react-router-dom'
import { setTutorialEnabled, useTutorialEnabled } from './Tutorial'

export function AppNav() {
  const location = useLocation()
  const tutorialEnabled = useTutorialEnabled()

  const isActive = (path: string) =>
    path === '/' ? location.pathname === '/' : location.pathname.startsWith(path)

  return (
    <Masthead>
      <MastheadMain>
        <MastheadBrand>
          <span style={{ fontWeight: 700, fontSize: '1.1rem', color: 'var(--pf-v6-global--Color--100)' }}>
            CCR-LLMs
          </span>
        </MastheadBrand>
      </MastheadMain>
      <MastheadContent style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
        <Nav variant="horizontal" aria-label="Main navigation">
          <NavList>
            <NavItem isActive={isActive('/')}>
              <Link to="/" style={{ textDecoration: 'none', color: 'inherit' }}>Tune</Link>
            </NavItem>
            <NavItem isActive={isActive('/run')}>
              <Link to="/run" style={{ textDecoration: 'none', color: 'inherit' }}>Run</Link>
            </NavItem>
            <NavItem isActive={isActive('/batches')}>
              <Link to="/batches" style={{ textDecoration: 'none', color: 'inherit' }}>Batches</Link>
            </NavItem>
            <NavItem isActive={isActive('/collections')}>
              <Link to="/collections" style={{ textDecoration: 'none', color: 'inherit' }}>Collections</Link>
            </NavItem>
          </NavList>
        </Nav>
        {location.pathname === '/' && (
          <Button
            variant="secondary"
            size="sm"
            style={{ marginLeft: 'auto' }}
            onClick={() => setTutorialEnabled(!tutorialEnabled)}
          >
            {tutorialEnabled ? 'Turn off tutorial' : 'Turn on tutorial'}
          </Button>
        )}
      </MastheadContent>
    </Masthead>
  )
}
