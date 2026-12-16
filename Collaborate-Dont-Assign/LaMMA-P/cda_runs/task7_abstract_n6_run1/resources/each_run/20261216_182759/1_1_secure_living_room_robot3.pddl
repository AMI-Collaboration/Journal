(define (problem secure_living_room_robot3)
  (:domain robot3)
  (:objects
    robot3 - robot
    sofa - object
    chair - object
    livingRoom - object
  )
  (:init
    (at robot3 livingRoom)
    (at-location sofa livingRoom)
    (at-location chair livingRoom)
    ;; Removed (inaction robot3) because it prevents all actions
  )
  (:goal
    (and
      ;; Assuming we want to achieve these states,
      ;; but need initial conditions or actions to change their states.
      (object-close robot3 sofa)
      (object-close robot3 chair)
    )
  )
)