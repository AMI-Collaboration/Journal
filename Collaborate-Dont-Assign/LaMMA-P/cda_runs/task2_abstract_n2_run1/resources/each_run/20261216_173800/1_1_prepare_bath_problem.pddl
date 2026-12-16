(define (problem prepare_bath_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    bathtub - object
    tap - object
  )
  (:init
    (at robot2 bathtub)
    ; Remove inaction predicate as actions cannot be performed while inaction is true.
    ; Ensure that the robot is at the tap, as it needs to interact with it.
    (at-location tap bathtub)
  )
  (:goal
    (and
      (object-close robot2 tap)
    )
  )
)