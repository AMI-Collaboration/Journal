(define (problem improve_lighting_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    lightSwitch - object
    bedroom - object
  )
  (:init
    (at robot2 bedroom)
    (at-location lightSwitch bedroom)
    ; Remove (inaction robot2) as it contradicts the precondition requirement for actions.
  )
  (:goal
    (and
      (switch-on robot2 lightSwitch)
    )
  )
)