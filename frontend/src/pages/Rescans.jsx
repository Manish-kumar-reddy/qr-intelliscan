import { useNavigate } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { Button, Card, CardBody, PageHeader } from '../components/ui/primitives'
import { RescanManager } from '../components/sessions'

/** Every rescan request and permission for the assessments this trainer (or any, for admins) manages. */
export default function Rescans() {
  const navigate = useNavigate()
  return (
    <>
      <PageHeader eyebrow="Assessments" title="Rescan requests"
        description="Students cannot change a confirmed answer themselves. Approving a request allows exactly one more answer for that student and question – nobody else’s answers reopen."
        actions={<Button variant="ghost" icon={ArrowLeft} onClick={() => navigate('/assessments')}>Assessments</Button>} />
      <Card><CardBody><RescanManager /></CardBody></Card>
    </>
  )
}
